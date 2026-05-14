#!/usr/bin/env python3
"""02_lammps_initial_scan.py — LAMMPS torsion scan with key dihedrals zeroed.

For each rotational path, sweep over T_init × K_max grid (default 4×5 = 20 scans/path).
Each scan = one SLURM job running 37 sequential LAMMPS calls. Per path, the smoothest
scan (lowest RMS d²E across the PES) is auto-picked and fed to 03_fit.

Smoothness metric per scan:
    rms_d²E (cyclic 2nd diff)
    plus max|d²E| and stddev|d²E| as tie-breakers

Output: 02_lammps_initial_scan/
  - <dihedral>__<scan>__T<T>_K<K>/   one dir per (path, T, K) combo, contains new.txt
  - sweep_results.csv                 one row per scan with smoothness metrics
  - best_choices.json                 per-path winning (T, K) + reason
  - REPORT.md                         ranked tables + heatmaps
  - plots/                            heatmap per path + best-PES preview (DFT vs LAMMPS)

Pause-gate after collect — user reviews REPORT.md + plots, accepts auto-pick or edits.

Usage:
  02_lammps_initial_scan.py --run-root <path> --mode prepare \\
       [--t-init "20,50,100,200"] [--k-max "500,1000,2000,3000,4000"] [--box 50.0]
  02_lammps_initial_scan.py --run-root <path> --mode submit
  02_lammps_initial_scan.py --run-root <path> --mode collect
"""
import argparse
import csv
import json
import math
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "lib"))
from data_file import (parse_dihedral_coeffs, write_with_replacements,
                       find_dihedral_type_for_atoms, parse_atoms,
                       zero_dihedral_types_through_bonds)  # noqa
from lammps_runner import write_scan_inputs, parse_new_txt  # noqa
from gates import pause_gate  # noqa
from reporting import write_report, mirror_plot, kv_table_md  # noqa
from drift import parse_xyz_multi  # noqa
from dihedral_geom import compute_dihedral  # noqa
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def load_manifest(run_root):
    return json.loads((Path(run_root) / "MANIFEST.json").read_text())


def zero_key_dihedral_coeffs(src_data, dst_data, key_quads):
    """Wrapper around the canonical zero_dihedral_types_through_bonds() in lib.
    Zeros ALL dihedral types whose central bond matches a key dihedral's central bond.
    Handles ring case (4 dihedrals through one inter-ring bond, possibly different types)
    and non-ring case (CH2-CH2: ~9 dihedrals, OCCO + many H-containing)."""
    zero_dihedral_types_through_bonds(src_data, dst_data, key_quads)


def smoothness_metric(angles, energies):
    """Compute RMS curvature, max|d²E|, std|d²E| (cyclic).
    Lower RMS curvature = smoother.
    """
    n = len(energies)
    if n < 3:
        return float("inf"), float("inf"), float("inf")
    dE = [energies[(i+1) % n] - energies[i] for i in range(n)]
    d2 = [dE[i] - dE[(i-1) % n] for i in range(n)]
    rms = math.sqrt(sum(x*x for x in d2) / n)
    mx = max(abs(x) for x in d2)
    sd = (sum(x*x for x in d2) / n - (sum(d2)/n)**2) ** 0.5
    return rms, mx, sd


def build_path_specific_data(src_data, dst_data, xyz_path, frame_index=0):
    """Copy src_data to dst_data with atom xyz REPLACED by DFT optimized.xyz frame.

    Returns the dict of new (atom_id) → (x, y, z) for downstream use.
    """
    frames = parse_xyz_multi(xyz_path)
    if not frames or frame_index >= len(frames):
        raise ValueError(f"xyz {xyz_path} has insufficient frames")
    fr = frames[frame_index]
    # 1-indexed atom_id mapping
    new_xyz = {i + 1: (a[1], a[2], a[3]) for i, a in enumerate(fr)}
    write_with_replacements(src_data, dst_data, new_atom_xyz=new_xyz)
    return new_xyz


def compute_path_other_restraints(data_path, scanned_quad, all_key_dihedrals):
    """For a path-specific data file, compute the current dihedral angle of each
    NON-SCANNED key dihedral. Returns list of (quad, angle_deg) tuples.
    """
    atoms = parse_atoms(data_path)  # {atom_id: (atype, q, x, y, z)}
    out = []
    for q in all_key_dihedrals:
        if tuple(q) == tuple(scanned_quad) or tuple(q) == tuple(reversed(scanned_quad)):
            continue
        try:
            p = [atoms[a][2:] for a in q]   # (x, y, z) tuple
            phi = compute_dihedral(*p)
            out.append((tuple(q), phi))
        except KeyError:
            continue
    return out


def prepare(run_root, t_inits, k_maxs, box_size, restrain_others=True,
            keep_other_restraints_at_T0=False, stage_suffix=""):
    manifest = load_manifest(run_root)
    paths_meta = manifest.get("paths_meta", {})
    stage = Path(run_root) / f"02_lammps_initial_scan{stage_suffix}"
    stage.mkdir(parents=True, exist_ok=True)
    submit_specs = []
    src_data = Path(run_root) / "00_inputs" / "molecule.data"

    # ALL backbone dihedrals (from structure-analyze topology) for the fit
    # restraint set. Even if user is fitting only OCCO this run, COCC dihedrals
    # must be restrained during heating to keep the conformer state stable.
    topology = json.loads((Path(run_root) / "00_inputs" / "topology.json").read_text())
    all_backbone = topology["structure"].get("heavy_atom_backbone_dihedrals",
                                              manifest["key_dihedrals"])

    # Pre-build a "zeroed key dihedrals" version of the production data file —
    # this template will be used as the starting point; per-path xyz replacement
    # then customizes each path's starting geometry.
    zeroed_data = stage / "molecule_keys_zero.data"
    zero_key_dihedral_coeffs(src_data, zeroed_data, manifest["key_dihedrals"])

    for q in manifest["key_dihedrals"]:
        for scan_csv in (Path(run_root) / "00_inputs" / "dft_scans_repaired").glob("*.csv"):
            name = scan_csv.stem
            meta = paths_meta.get(name) or paths_meta.get(name.removesuffix("_pes"), {})
            scanned = tuple(meta.get("scanned_atoms", []))
            if scanned and scanned != tuple(q) and scanned != tuple(reversed(q)):
                continue
            xyz_path = meta.get("xyz_path")
            if not xyz_path or not Path(xyz_path).exists():
                print(f"[WARN] no xyz for {name}; skipping path-specific structure")
                continue

            # Build path-specific starting structure (xyz from DFT step 0)
            path_data = stage / f"start_{name}.data"
            build_path_specific_data(zeroed_data, path_data, xyz_path, frame_index=0)
            # Compute non-scanned key dihedral targets for fit restraints
            if restrain_others:
                other_targets = compute_path_other_restraints(
                    path_data, scanned_quad=tuple(q),
                    all_key_dihedrals=all_backbone,
                )
                print(f"[prepare] {name}: starting struct from {Path(xyz_path).name} step 0; "
                      f"other-key-dihedral targets: {[(t[0], round(t[1],1)) for t in other_targets]}")
            else:
                other_targets = []
                print(f"[prepare] {name}: starting struct from {Path(xyz_path).name} step 0; "
                      f"OTHER dihedrals UNRESTRAINED during heating (--no-other-restraints)")

            for t in t_inits:
                for k in k_maxs:
                    sub = stage / f"{'-'.join(map(str,q))}__{name}__T{int(t)}_K{int(k)}"
                    sub.mkdir(parents=True, exist_ok=True)
                    shutil.copy(path_data, sub / "molecule.data")
                    write_scan_inputs(sub, "molecule.data", scan_atoms=tuple(q),
                                      T_init=float(t), K_max=float(k),
                                      box_size=box_size,
                                      name=f"sweep_{name}_T{int(t)}_K{int(k)}",
                                      other_restraints=other_targets,
                                      keep_other_restraints_at_T0=keep_other_restraints_at_T0)
                    submit_specs.append({"dihedral": list(q), "scan_name": name,
                                         "T_init": float(t), "K_max": float(k),
                                         "dir": str(sub.resolve()),
                                         "other_restraints": [(list(q2), a) for q2, a in other_targets]})

    with open(stage / "submit_specs.json", "w") as f:
        json.dump({"box_size": box_size, "t_inits": t_inits, "k_maxs": k_maxs,
                   "specs": submit_specs}, f, indent=2)
    print(f"[prepare] {len(submit_specs)} scan dirs written under {stage}")


def submit(run_root, stage_suffix=""):
    stage = Path(run_root) / f"02_lammps_initial_scan{stage_suffix}"
    specs = json.loads((stage / "submit_specs.json").read_text())["specs"]
    job_ids = []
    for s in specs:
        out = subprocess.run(["sbatch", str(Path(s["dir"]) / "submit.slurm")],
                             cwd=s["dir"], capture_output=True, text=True)
        if out.returncode != 0:
            print(f"[submit ERROR] {s['dir']}: {out.stderr}"); continue
        job_ids.append({**s, "job_id": out.stdout.strip().split()[-1]})
    with open(stage / "job_ids.json", "w") as f:
        json.dump(job_ids, f, indent=2)
    print(f"[submit] {len(job_ids)} jobs queued.")


def wait_for_jobs(run_root, poll=30, stage_suffix=""):
    stage = Path(run_root) / f"02_lammps_initial_scan{stage_suffix}"
    pending = {j["job_id"] for j in json.loads((stage / "job_ids.json").read_text())}
    while pending:
        out = subprocess.run(["squeue", "-h", "-o", "%i", "-u", subprocess.getoutput("whoami")],
                              capture_output=True, text=True)
        running = set(out.stdout.strip().split())
        pending = pending & running
        if pending:
            print(f"[wait] {len(pending)} jobs still queued/running...")
            time.sleep(poll)


def collect(run_root, interactive=True, stage_suffix=""):
    stage = Path(run_root) / f"02_lammps_initial_scan{stage_suffix}"
    plots_dir = stage / "plots"
    plots_dir.mkdir(parents=True, exist_ok=True)
    specs = json.loads((stage / "submit_specs.json").read_text())["specs"]

    rows = []
    by_path = {}
    for spec in specs:
        d = Path(spec["dir"])
        new_txt = d / "new.txt"
        if not new_txt.exists():
            rows.append({**spec, "status": "MISSING new.txt"})
            continue
        pes = parse_new_txt(new_txt)
        if not pes:
            rows.append({**spec, "status": "EMPTY new.txt"})
            continue
        angles = [a for a, _ in pes]
        energies = [e for _, e in pes]
        rms_d2, max_d2, std_d2 = smoothness_metric(angles, energies)
        rows.append({**spec, "status": "ok", "n_points": len(pes),
                     "rms_d2": rms_d2, "max_d2": max_d2, "std_d2": std_d2,
                     "energies": energies, "angles": angles})
        key = (tuple(spec["dihedral"]), spec["scan_name"])
        by_path.setdefault(key, []).append(rows[-1])

    # Per-path: pick best (T, K) by lowest rms_d2; tie-break with max_d2
    best_choices = {}
    table_rows = []
    for (q, scan), candidates in by_path.items():
        ok = [c for c in candidates if c["status"] == "ok"]
        if not ok:
            continue
        ok.sort(key=lambda c: (c["rms_d2"], c["max_d2"]))
        best = ok[0]
        label = "-".join(map(str, q))
        best_choices[f"{label}__{scan}"] = {
            "dihedral": list(q), "scan": scan,
            "T_init": best["T_init"], "K_max": best["K_max"],
            "rms_d2": best["rms_d2"], "max_d2": best["max_d2"],
            "all_candidates_ranked": [
                {"T": c["T_init"], "K": c["K_max"], "rms_d2": c["rms_d2"],
                 "max_d2": c["max_d2"]} for c in ok
            ],
        }
        table_rows.append({
            "path": f"{label} / {scan}",
            "best_T": int(best["T_init"]),
            "best_K": int(best["K_max"]),
            "rms_d²E": f"{best['rms_d2']:.3f}",
            "max_|d²E|": f"{best['max_d2']:.3f}",
            "candidates": len(ok),
        })

        # Heatmap for this path
        ts = sorted({c["T_init"] for c in ok})
        ks = sorted({c["K_max"] for c in ok})
        Z = np.full((len(ts), len(ks)), np.nan)
        for c in ok:
            i = ts.index(c["T_init"]); j = ks.index(c["K_max"])
            Z[i, j] = c["rms_d2"]
        fig, ax = plt.subplots(figsize=(8, 5))
        im = ax.imshow(Z, cmap="viridis_r", aspect="auto")
        ax.set_xticks(range(len(ks))); ax.set_xticklabels([f"{int(k)}" for k in ks])
        ax.set_yticks(range(len(ts))); ax.set_yticklabels([f"{int(t)}" for t in ts])
        ax.set_xlabel("K_max (restraint)", fontsize=12)
        ax.set_ylabel("T_init (K)", fontsize=12)
        ax.set_title(f"Smoothness heatmap (RMS d²E) — {label} / {scan}\n"
                     f"best: T={int(best['T_init'])}, K={int(best['K_max'])} "
                     f"(rms_d²E={best['rms_d2']:.3f})",
                     fontsize=12, fontweight="bold")
        for i in range(len(ts)):
            for j in range(len(ks)):
                v = Z[i, j]
                ax.text(j, i, f"{v:.2f}", ha="center", va="center",
                        color="white" if v > np.nanmean(Z) else "black", fontsize=9)
        plt.colorbar(im, ax=ax, label="RMS d²E (kcal/mol)")
        # Mark best
        ax.scatter(ks.index(best["K_max"]), ts.index(best["T_init"]),
                    marker="*", s=300, color="red", edgecolor="black", zorder=10)
        plt.tight_layout()
        out_path = plots_dir / f"heatmap_{label}__{scan}.png"
        plt.savefig(out_path, dpi=300, bbox_inches="tight")
        plt.close(fig)
        mirror_plot(out_path, run_root)

        # Best-scan PES plot vs DFT. Use the SAME DFT data as Stage 01 plots:
        # repaired csv (angle_deg = Gaussian constraint convention). To put LAMMPS
        # on the same axis, detect Gaussian's sign relationship between constraint
        # and actual_phi from the raw csv: if constraint = -actual (typical for
        # most atom orderings), negate LAMMPS angle1 (which equals actual_phi
        # after the +180 fix) before plotting. Otherwise plot as-is.
        repaired_csv = (Path(run_root) / "00_inputs"
                        / "dft_scans_repaired" / f"{scan}.csv")
        # LAMMPS angle1 and DFT actual_phi_deg use the SAME convention; plot directly.
        lmp_pts = [((a % 360.0), e) for a, e in zip(best["angles"], best["energies"])]
        e0_l = min(p[1] for p in lmp_pts); lmp_pts = [(a, e - e0_l) for a, e in lmp_pts]
        lmp_dict = {round(a): e for a, e in lmp_pts}
        # DFT from repaired csv (Stage 01 output) — same source as 01_dft_outlier_audit/plots
        dft_dict = {}
        dft_src = repaired_csv if repaired_csv.exists() else raw_csv
        for r in csv.DictReader(open(dft_src)):
            col = "angle_deg" if "angle_deg" in r else "constraint_angle_deg"
            a = float(r[col]) % 360.0
            a_round = round(a / 10.0) * 10.0
            if a_round >= 360: a_round -= 360
            e = float(r["E_kcal_per_mol_rel_global"])
            if a_round in dft_dict:
                if e < dft_dict[a_round]: dft_dict[a_round] = e
            else:
                dft_dict[a_round] = e
        e0_d = min(dft_dict.values())
        dft_dict = {a: e - e0_d for a, e in dft_dict.items()}
        # Close loop ONLY if exactly one endpoint missing
        for d in (lmp_dict, dft_dict):
            if 0 in d and 360 not in d: d[360] = d[0]
            elif 360 in d and 0 not in d: d[0] = d[360]
        lmp_pts = sorted(lmp_dict.items())
        dft_pts = sorted(dft_dict.items())
        fig, ax = plt.subplots(figsize=(11, 5))
        if dft_pts:
            ax.plot([a for a,_ in dft_pts], [e for _,e in dft_pts],
                    "o-", lw=2, ms=6, color="#1f77b4", label="DFT")
        ax.plot([a for a,_ in lmp_pts], [e for _,e in lmp_pts],
                "s-", lw=2, ms=6, color="#d62728", label=f"LAMMPS T={int(best['T_init'])} K={int(best['K_max'])}")
        ax.set_xlabel("scanned dihedral (deg)", fontsize=12)
        ax.set_ylabel("PE relative to min (kcal/mol)", fontsize=12)
        ax.set_title(f"DFT vs LAMMPS — {label} / {scan}",
                     fontsize=13, fontweight="bold")
        ax.set_xlim(0, 360); ax.grid(True, ls=":", alpha=0.3)
        ax.legend(loc="best", fontsize=11)
        plt.tight_layout()
        out_path = plots_dir / f"best_pes_{label}__{scan}.png"
        plt.savefig(out_path, dpi=300, bbox_inches="tight")
        plt.close(fig)
        mirror_plot(out_path, run_root)

    with open(stage / "best_choices.json", "w") as f:
        json.dump(best_choices, f, indent=2)

    # CSV with all rows (for downstream analysis)
    with open(stage / "sweep_results.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["path", "scan", "T_init", "K_max", "status",
                     "rms_d2", "max_d2", "std_d2", "n_points"])
        for r in rows:
            w.writerow(["-".join(map(str, r["dihedral"])), r["scan_name"],
                        r["T_init"], r["K_max"], r["status"],
                        f"{r.get('rms_d2','-'):.4g}" if r.get('status')=='ok' else "—",
                        f"{r.get('max_d2','-'):.4g}" if r.get('status')=='ok' else "—",
                        f"{r.get('std_d2','-'):.4g}" if r.get('status')=='ok' else "—",
                        r.get("n_points", "—")])

    # REPORT.md
    write_report(stage,
                 "Stage 02 — LAMMPS scan robustness sweep",
                 [
                     ("Algorithm",
                      "For each rotational path, sweep over T_init × K_max grid (default "
                      "5×5 = 25 scans/path). Each scan uses two-phase protocol: "
                      "step 1 heats from T_init then Langevin to 0 with restraint ramping "
                      "0 → K_max; step 2 holds T=0 with restraint K_max; minimize, print PE. "
                      "Smoothness ranked by RMS d²E across the full PES (cyclic 2nd diff). "
                      "Lower = smoother."),
                     ("Per-path best (T_init, K_max)",
                      kv_table_md(table_rows,
                                   ["path", "best_T", "best_K", "rms_d²E",
                                    "max_|d²E|", "candidates"])),
                     ("Outputs",
                      "- `sweep_results.csv` — every (T,K) × path row with metrics\n"
                      "- `best_choices.json` — auto-picked winners + ranked alternatives\n"
                      "- `plots/heatmap_<path>.png` — 5×5 RMS d²E heatmaps with best marked ★\n"
                      "- `plots/best_pes_<path>.png` — best-scan PES preview"),
                     ("Next step",
                      "Review the heatmaps + best-PES plots. If you accept the auto-picks, "
                      "rerun fit with `--use-sweep-best`:\n\n"
                      "    python3 ~/.claude/skills/dihedral-fit-pipeline/scripts/Fitting.py "
                      "--run-root <root> --mode auto\n\n"
                      "If you want a different (T, K) for any path, edit `best_choices.json` "
                      "before running fit."),
                 ])

    print(f"[collect] {len(by_path)} paths processed; {len(rows)} total scan results.")
    summary = [f"{len(by_path)} paths × ~25 scans each = {len(rows)} sweep results"]
    for r in table_rows:
        summary.append(f"  {r['path']}: best T={r['best_T']}, K={r['best_K']}, "
                        f"RMS_d²E={r['rms_d²E']}, max|d²E|={r['max_|d²E|']}")
    if not pause_gate("Stage 02 — LAMMPS scan robustness sweep",
                       summary, plots_dir, stage / "REPORT.md",
                       interactive=interactive):
        sys.exit("Halted by user at Stage 02 gate.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-root", required=True)
    ap.add_argument("--mode", choices=["prepare", "submit", "collect", "auto"],
                    default="auto")
    ap.add_argument("--t-init", default="20,50,100,200",
                    help="comma-separated T_init list (300K dropped — caused 'bond atoms missing' crashes)")
    ap.add_argument("--k-max", default="500,1000,2000,3000,4000",
                    help="comma-separated K_max list")
    ap.add_argument("--box", type=float, default=50.0,
                    help="cubic box size in Angstrom (default 50.0)")
    ap.add_argument("--no-interactive", action="store_true")
    ap.add_argument("--no-other-restraints", action="store_true",
                    help="Disable fit restraints on non-scanned backbone dihedrals.")
    ap.add_argument("--restraint-mode",
                    choices=["fit-only", "always-on"],
                    default="always-on",
                    help="always-on (default, validated DME 2026-05): other-key-dihedral "
                         "restraints kept throughout Langevin heat AND T=0 hold + minimize "
                         "(preserves D1/D3 conformer state, drift <2.2° in DME tests). "
                         "fit-only : restraints removed at T=0 — drifts 100°+.")
    ap.add_argument("--stage-suffix", default="",
                    help="Suffix appended to the 02_lammps_initial_scan stage dir name "
                         "(e.g. _A_fitonly). Use to run multiple variants in parallel.")
    args = ap.parse_args()

    t_inits = [float(x) for x in args.t_init.split(",")]
    k_maxs = [float(x) for x in args.k_max.split(",")]
    keep_T0 = (args.restraint_mode == "always-on")

    if args.mode in ("prepare", "auto"):
        prepare(args.run_root, t_inits, k_maxs, args.box,
                restrain_others=not args.no_other_restraints,
                keep_other_restraints_at_T0=keep_T0,
                stage_suffix=args.stage_suffix)
    if args.mode in ("submit", "auto"):
        submit(args.run_root, stage_suffix=args.stage_suffix)
    if args.mode == "auto":
        wait_for_jobs(args.run_root, stage_suffix=args.stage_suffix)
    if args.mode in ("collect", "auto"):
        collect(args.run_root, interactive=not args.no_interactive,
                stage_suffix=args.stage_suffix)


if __name__ == "__main__":
    main()
