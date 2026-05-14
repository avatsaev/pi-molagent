#!/usr/bin/env python3
"""04_verification.py — verify each fit candidate by replaying LAMMPS with it plugged in.

Two phases (auto-detected terminal-vs-internal order, user-confirmable):
  Phase 1 (terminal family, e.g. COCC):
    For each candidate in candidates[terminal_family]:
      For each scan path in terminal family:
        Build data file with this candidate plugged in (internal family zeroed).
        Apply path-specific xyz starting structure (DFT step 0).
        Run LAMMPS scan with internal-family dihedrals restrained at step-0 target.
      max_RMSE = max RMSE across paths
    Rank candidates. Winners = candidates within tolerance of best max_RMSE.

  Phase 2 (internal family, e.g. OCCO):
    Plug the winning-1 terminal coefs into the data file.
    For each candidate in candidates[internal_family]:
      For each scan path in internal family:
        Build data file with winning terminal + this internal candidate.
        Run LAMMPS scan with terminal-family dihedrals restrained at step-0 target.
      max_RMSE = max RMSE across paths
    Rank, pick winners.

Output: 04_verification/
  - phase1/<cand>__on_<path>/   LAMMPS scan dirs
  - phase1/ranking.json + plots/phase1_ranking.png
  - phase2/ same
  - winners.json    top candidates per family
  - REPORT.md
"""
import argparse
import csv
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "lib"))
from data_file import (parse_dihedral_coeffs, write_with_replacements,
                       find_dihedral_type_for_atoms, parse_atoms,
                       zero_dihedral_types_through_bonds)  # noqa
from lammps_runner import write_scan_inputs, parse_new_txt  # noqa
from dihedral_geom import compute_dihedral  # noqa
from drift import parse_xyz_multi  # noqa
from gates import pause_gate  # noqa
from reporting import write_report, mirror_plot  # noqa
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


CONFIG = {
    "WINNER_TOL_KCAL": 0.10,   # candidates within this of best max_RMSE = co-winners
    "POLL_INTERVAL_S": 30,
}


def load_manifest(run_root):
    return json.loads((Path(run_root) / "MANIFEST.json").read_text())


# ── Terminal vs internal classification (heavy-degree heuristic) ─────────────
def parse_heavy_neighbors(data_path):
    SECTIONS = {"Masses", "Pair Coeffs", "Bond Coeffs", "Angle Coeffs", "Dihedral Coeffs",
                "Improper Coeffs", "Atoms", "Velocities", "Bonds", "Angles", "Dihedrals", "Impropers"}
    section, masses, atoms, bonds = None, {}, {}, []
    for ln in Path(data_path).read_text().splitlines():
        s = ln.strip()
        if not s: continue
        head = s.split("#")[0].strip()
        if head in SECTIONS:
            section = head; continue
        parts = s.split()
        if section == "Masses" and len(parts) >= 2:
            try: masses[int(parts[0])] = float(parts[1])
            except: pass
        elif section == "Atoms" and len(parts) >= 7:
            try: atoms[int(parts[0])] = int(parts[2])
            except: pass
        elif section == "Bonds" and len(parts) >= 4:
            try: bonds.append((int(parts[2]), int(parts[3])))
            except: pass
    def is_heavy(a): return masses.get(atoms.get(a, 0), 0) > 1.5
    nbr = {a: [] for a in atoms}
    for a, b in bonds:
        if is_heavy(a) and is_heavy(b):
            nbr[a].append(b); nbr[b].append(a)
    return nbr


def order_terminal_first(key_dihedrals, data_path):
    nbr = parse_heavy_neighbors(data_path)
    def score(q):
        return min(len(nbr.get(q[0], [])), len(nbr.get(q[3], [])))
    return sorted(key_dihedrals, key=lambda q: score(q))


def family_label(q, manifest):
    paths_meta = manifest.get("paths_meta", {})
    for name, meta in paths_meta.items():
        if tuple(meta.get("scanned_atoms", [])) == tuple(q):
            return meta.get("family", "-".join(map(str, q)))
    return "-".join(map(str, q))


def family_paths(family, manifest):
    """Return unique (scan_name_no_pes, meta) pairs in this family."""
    out, seen = [], set()
    for name, meta in manifest.get("paths_meta", {}).items():
        if meta.get("family") != family: continue
        key = name.removesuffix("_pes")
        if key in seen: continue
        seen.add(key); out.append((key, meta))
    return out


# ── Build data file with candidate coefs ─────────────────────────────────────
def build_data_with_candidate(src_data, dst_data, focal_quad,
                               candidate_coefs, other_family_coefs, all_key_quads,
                               xyz_path, frame_index=0):
    """Build a verify data file with the SAME baseline as stage 02 LAMMPS_zero
    (= all dihedral types through key central bonds zeroed), then plug the
    candidate coefs into the focal-family type and (optional) other-family coefs
    into the other-key-family type. This guarantees that the only difference
    between LMP0 (stage 02) and LMPv (this stage) is the plugged candidate —
    otherwise H-containing dihedral types (HC-CT-OS-CT, OS-CT-CT-HC, HC-CT-CT-HC)
    that are zeroed in stage 02 but original in src_data contribute an extra
    1-2 kcal/mol of edihed energy and break the verify <-> fit consistency.
    """
    # Step 1: zero every dihedral type that passes through a key central bond
    # (matches stage 02 LAMMPS_zero exactly).
    import tempfile, os
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".data")
    tmp.close()
    try:
        zero_dihedral_types_through_bonds(src_data, tmp.name, list(all_key_quads))
        coeffs = parse_dihedral_coeffs(tmp.name)
        new_coeffs = dict(coeffs)

        focal_type = find_dihedral_type_for_atoms(tmp.name, tuple(focal_quad))
        if focal_type is None:
            raise RuntimeError(f"No dihedral type matches focal atoms {focal_quad}")
        new_coeffs[focal_type] = list(candidate_coefs)

        for q in all_key_quads:
            if tuple(q) == tuple(focal_quad): continue
            t = find_dihedral_type_for_atoms(tmp.name, tuple(q))
            if t is None or t == focal_type: continue
            if other_family_coefs is not None:
                new_coeffs[t] = list(other_family_coefs)
            # else: stays zeroed from the bond-based zero pass above

        new_xyz = None
        if xyz_path and Path(xyz_path).exists():
            frames = parse_xyz_multi(xyz_path)
            if frames and frame_index < len(frames):
                fr = frames[frame_index]
                new_xyz = {i + 1: (a[1], a[2], a[3]) for i, a in enumerate(fr)}
        write_with_replacements(tmp.name, dst_data,
                                 new_dihedral_coeffs=new_coeffs,
                                 new_atom_xyz=new_xyz)
    finally:
        try: os.unlink(tmp.name)
        except OSError: pass


def compute_other_restraints(data_path, scanned_quad, all_key_quads):
    atoms = parse_atoms(data_path)
    out = []
    for q in all_key_quads:
        if tuple(q) == tuple(scanned_quad) or tuple(q) == tuple(reversed(scanned_quad)):
            continue
        try:
            p = [atoms[a][2:] for a in q]
            phi = compute_dihedral(*p)
            out.append((tuple(q), phi))
        except KeyError:
            continue
    return out


# ── Phase prep / submit / wait / collect ─────────────────────────────────────
def prepare_phase(run_root, phase, candidates, family, all_key_quads,
                   other_family_coefs, manifest, T_init=20.0, K_max=500.0, box_size=50.0):
    stage = Path(run_root) / "04_verification" / f"phase{phase}"
    stage.mkdir(parents=True, exist_ok=True)
    src_data = Path(run_root) / "00_inputs" / "molecule.data"

    # Restrain ALL heavy-atom backbone dihedrals (same as stage 02 LAMMPS_zero),
    # not just the user-declared key dihedrals. Otherwise the non-key backbone
    # dihedral drifts during the verification scan and the PE differs from the
    # LAMMPS_zero that the fit was calibrated against.
    topology = json.loads((Path(run_root) / "00_inputs" / "topology.json").read_text())
    all_backbone_quads = [tuple(q) for q in
                          topology["structure"].get("heavy_atom_backbone_dihedrals",
                                                     list(all_key_quads))]

    paths = family_paths(family, manifest)
    specs = []
    for c_idx, cand in enumerate(candidates):
        focal_q = tuple(cand["dihedral"])
        for scan_name, meta in paths:
            sub = stage / f"c{c_idx:02d}_{cand['scan']}_half{cand['half']}__on_{scan_name}"
            sub.mkdir(parents=True, exist_ok=True)
            data_file = sub / "molecule.data"
            build_data_with_candidate(
                src_data, data_file,
                focal_quad=focal_q,
                candidate_coefs=cand["coeffs"],
                other_family_coefs=other_family_coefs,
                all_key_quads=all_key_quads,
                xyz_path=meta.get("xyz_path"),
                frame_index=0,
            )
            other_targets = compute_other_restraints(data_file, focal_q, all_backbone_quads)
            write_scan_inputs(
                sub, "molecule.data", scan_atoms=focal_q,
                T_init=T_init, K_max=K_max, box_size=box_size,
                name=f"verify_p{phase}_c{c_idx:02d}_{scan_name}",
                other_restraints=other_targets,
                keep_other_restraints_at_T0=True,
            )
            specs.append({
                "phase": phase, "candidate_idx": c_idx,
                "family": cand["family"], "scan": cand["scan"],
                "half": cand["half"], "N": cand["N"],
                "rmse_full_fit": cand["rmse_full"],
                "dihedral": list(focal_q), "scan_name": scan_name,
                "dir": str(sub.resolve()),
            })

    (stage / "submit_specs.json").write_text(json.dumps({"specs": specs}, indent=2))
    print(f"[phase {phase} prepare] {len(specs)} scan dirs ready in {stage}")
    return specs


def submit_phase(run_root, phase):
    stage = Path(run_root) / "04_verification" / f"phase{phase}"
    specs = json.loads((stage / "submit_specs.json").read_text())["specs"]
    job_ids = []
    for s in specs:
        out = subprocess.run(["sbatch", "submit.slurm"], cwd=s["dir"],
                              capture_output=True, text=True)
        if out.returncode != 0:
            print(f"[submit ERROR] {s['dir']}: {out.stderr.strip()}"); continue
        job_ids.append({**s, "job_id": out.stdout.strip().split()[-1]})
    (stage / "job_ids.json").write_text(json.dumps(job_ids, indent=2))
    print(f"[phase {phase} submit] {len(job_ids)} jobs queued")


def wait_phase(run_root, phase):
    stage = Path(run_root) / "04_verification" / f"phase{phase}"
    jobs = json.loads((stage / "job_ids.json").read_text())
    pending = {j["job_id"] for j in jobs}
    while pending:
        out = subprocess.run(["squeue", "-h", "-o", "%i", "-u", subprocess.getoutput("whoami")],
                              capture_output=True, text=True)
        running = set(out.stdout.strip().split())
        pending = pending & running
        if pending:
            print(f"[wait phase {phase}] {len(pending)} jobs still running...")
            time.sleep(CONFIG["POLL_INTERVAL_S"])


def collect_phase(run_root, phase, dft_repaired_dir):
    stage = Path(run_root) / "04_verification" / f"phase{phase}"
    plots_dir = stage / "plots"; plots_dir.mkdir(exist_ok=True)
    specs = json.loads((stage / "submit_specs.json").read_text())["specs"]

    per_cand = {}
    for s in specs:
        cidx = s["candidate_idx"]
        per_cand.setdefault(cidx, {
            "candidate_idx": cidx, "family": s["family"], "scan": s["scan"],
            "half": s["half"], "N": s["N"], "rmse_full_fit": s["rmse_full_fit"],
            "per_path": {}})
        new_txt = Path(s["dir"]) / "new.txt"
        if not new_txt.exists():
            per_cand[cidx]["per_path"][s["scan_name"]] = None; continue
        lmp_raw = parse_new_txt(new_txt)

        # LAMMPS angle1 and DFT actual_phi_deg use the SAME convention.
        lmp_pts = [((a % 360.0), e) for a, e in lmp_raw]
        e0 = min(e for _, e in lmp_pts); lmp_pts = sorted((a, e - e0) for a, e in lmp_pts)

        dft_csv = Path(dft_repaired_dir) / f"{s['scan_name']}_pes.csv"
        if not dft_csv.exists():
            dft_csv = Path(dft_repaired_dir) / f"{s['scan_name']}.csv"
        dft_rows = []
        with open(dft_csv) as f:
            for r in csv.DictReader(f):
                try:
                    a = float(r.get("angle_deg") or r.get("constraint_angle_deg")) % 360.0
                    e = float(r.get("E_kcal_per_mol_rel_global") or r.get("E_kcal_per_mol"))
                    dft_rows.append((a, e))
                except (KeyError, ValueError, TypeError):
                    continue
        dft_rows.sort()
        e0d = min(e for _, e in dft_rows)
        # Bin both to the 10° grid (Gaussian's actual_phi is ~10e-5 off from integers;
        # LAMMPS is exact integers). Without binning, set intersection misses every point.
        def bin10(a):
            r = round(a / 10.0) * 10.0
            return 0.0 if r >= 360 else r
        dft_dict = {}
        for a, e in dft_rows:
            k = bin10(a)
            # If duplicate key (e.g. ~0 and ~360 both bin to 0), keep lower-E
            if k not in dft_dict or (e - e0d) < dft_dict[k]:
                dft_dict[k] = e - e0d
        lmp_dict = {}
        for a, e in lmp_pts:
            k = bin10(a)
            if k not in lmp_dict:
                lmp_dict[k] = e
        common = sorted(set(dft_dict) & set(lmp_dict))
        if not common:
            per_cand[cidx]["per_path"][s["scan_name"]] = None; continue
        diffs = [dft_dict[a] - lmp_dict[a] for a in common]
        rmse = float(np.sqrt(np.mean(np.array(diffs) ** 2)))
        per_cand[cidx]["per_path"][s["scan_name"]] = rmse

    rows = list(per_cand.values())
    for r in rows:
        rmses = [v for v in r["per_path"].values() if v is not None]
        r["max_rmse"] = max(rmses) if rmses else float("inf")
    rows.sort(key=lambda r: r["max_rmse"])
    best = rows[0]["max_rmse"] if rows else float("inf")
    for r in rows:
        r["is_winner"] = (r["max_rmse"] - best) <= CONFIG["WINNER_TOL_KCAL"]

    (stage / "ranking.json").write_text(json.dumps(rows, indent=2, default=str))

    # Per-path overlay plots: DFT + all candidate LAMMPS replays on one panel.
    path_to_curves = {}   # {scan_name: {"dft": [(a,e)], "cands": [{"cidx":..., "label":..., "lmp":[(a,e)], "rmse":...}]}}
    for s in specs:
        cidx = s["candidate_idx"]; scan_name = s["scan_name"]
        new_txt = Path(s["dir"]) / "new.txt"
        if not new_txt.exists(): continue
        lmp_raw = parse_new_txt(new_txt)
        # LAMMPS angle1 and DFT actual_phi_deg use the SAME convention.
        lmp_pts = [((a % 360.0), e) for a, e in lmp_raw]
        e0 = min(e for _, e in lmp_pts); lmp_pts = sorted((a, e - e0) for a, e in lmp_pts)

        if scan_name not in path_to_curves:
            dft_csv = Path(dft_repaired_dir) / f"{scan_name}_pes.csv"
            if not dft_csv.exists():
                dft_csv = Path(dft_repaired_dir) / f"{scan_name}.csv"
            dft_rows = []
            with open(dft_csv) as f:
                for r in csv.DictReader(f):
                    try:
                        aa = float(r.get("angle_deg") or r.get("constraint_angle_deg")) % 360.0
                        ee = float(r.get("E_kcal_per_mol_rel_global") or r.get("E_kcal_per_mol"))
                        dft_rows.append((aa, ee))
                    except (KeyError, ValueError, TypeError):
                        continue
            dft_rows.sort()
            e0d = min(e for _, e in dft_rows)
            dft_rows = [(a, e - e0d) for a, e in dft_rows]
            path_to_curves[scan_name] = {"dft": dft_rows, "cands": []}

        cand_meta = per_cand[cidx]
        path_to_curves[scan_name]["cands"].append({
            "cidx": cidx,
            "label": f"c{cidx:02d} {cand_meta['scan']}_half{cand_meta['half']} N={cand_meta['N']}",
            "lmp": lmp_pts,
            "rmse": per_cand[cidx]["per_path"].get(scan_name),
            "is_winner": (per_cand[cidx]["max_rmse"] - best) <= CONFIG["WINNER_TOL_KCAL"],
        })

    cmap = ["#d62728", "#2ca02c", "#9467bd", "#ff7f0e", "#8c564b", "#e377c2"]

    # Per-(candidate, path) plot: DFT vs ONE candidate's LAMMPS replay
    for scan_name, curves in path_to_curves.items():
        dft = curves["dft"]
        for c in curves["cands"]:
            fig, ax = plt.subplots(figsize=(11, 5.5))
            ax.plot([a for a, _ in dft], [e for _, e in dft], "o-", color="#1f77b4",
                    lw=2.5, ms=7, label="DFT (repaired)")
            rmse_str = f"{c['rmse']:.3f}" if c['rmse'] is not None else "—"
            star = " ★ WINNER" if c["is_winner"] else ""
            ax.plot([a for a, _ in c["lmp"]], [e for _, e in c["lmp"]], "s-",
                    color="#d62728", lw=2.0, ms=6,
                    label=f"LAMMPS replay c{c['cidx']:02d} {c['label'].split(maxsplit=1)[1]}  RMSE={rmse_str}{star}")
            ax.set_xlabel("scanned dihedral (deg)", fontsize=12)
            ax.set_ylabel("PE relative to min (kcal/mol)", fontsize=12)
            ax.set_title(f"Phase {phase} — c{c['cidx']:02d} on {scan_name}", fontsize=13, fontweight="bold")
            ax.set_xlim(0, 360); ax.grid(True, ls=":", alpha=0.4)
            ax.legend(loc="best", fontsize=10)
            plt.tight_layout()
            op = plots_dir / f"phase{phase}_c{c['cidx']:02d}_on_{scan_name}.png"
            plt.savefig(op, dpi=300, bbox_inches="tight"); plt.close(fig)
            mirror_plot(op, run_root)

    for scan_name, curves in path_to_curves.items():
        fig, ax = plt.subplots(figsize=(12, 6))
        dft = curves["dft"]
        ax.plot([a for a, _ in dft], [e for _, e in dft], "o-", color="#1f77b4",
                lw=2.5, ms=7, label="DFT (repaired)")
        for i, c in enumerate(sorted(curves["cands"], key=lambda x: x["cidx"])):
            style = "--" if not c["is_winner"] else "-"
            lw = 2.0 if c["is_winner"] else 1.5
            rmse_str = f"{c['rmse']:.3f}" if c['rmse'] is not None else "—"
            ax.plot([a for a, _ in c["lmp"]], [e for _, e in c["lmp"]],
                    marker="s", linestyle=style, lw=lw, ms=5, color=cmap[i % len(cmap)],
                    label=f"{c['label']}  RMSE={rmse_str}" + (" ★" if c["is_winner"] else ""))
        ax.set_xlabel("scanned dihedral (deg)", fontsize=12)
        ax.set_ylabel("PE relative to min (kcal/mol)", fontsize=12)
        ax.set_title(f"Phase {phase} — DFT vs all candidates  on  {scan_name}",
                     fontsize=13, fontweight="bold")
        ax.set_xlim(0, 360); ax.grid(True, ls=":", alpha=0.4)
        ax.legend(loc="best", fontsize=9)
        plt.tight_layout()
        op = plots_dir / f"phase{phase}_overlay_{scan_name}.png"
        plt.savefig(op, dpi=300, bbox_inches="tight"); plt.close(fig)
        mirror_plot(op, run_root)

    fig, ax = plt.subplots(figsize=(11, 5))
    labels = [f"c{r['candidate_idx']:02d} {r['scan']} {r['half']}" for r in rows]
    vals = [r["max_rmse"] for r in rows]
    colors = ["#2ca02c" if r["is_winner"] else "#999999" for r in rows]
    ax.bar(range(len(rows)), vals, color=colors)
    ax.set_xticks(range(len(rows))); ax.set_xticklabels(labels, rotation=30, ha="right", fontsize=9)
    ax.set_ylabel("max RMSE across family paths (kcal/mol)", fontsize=11)
    ax.set_title(f"Phase {phase} — verification ranking  (green = winners)", fontsize=13, fontweight="bold")
    ax.grid(True, axis="y", ls=":", alpha=0.4)
    plt.tight_layout()
    bp = plots_dir / f"phase{phase}_ranking.png"
    plt.savefig(bp, dpi=300, bbox_inches="tight"); plt.close(fig)
    mirror_plot(bp, run_root)
    return rows


def prepare_phase3(run_root, phase2_winners, terminal_winner_coefs, terminal_q,
                    terminal_family, key_quads, manifest, candidates,
                    T_init=20.0, K_max=500.0, box_size=50.0):
    """Phase 3 (crosscheck): plug terminal-winner coefs into the focal type AND
    each phase-2-winner's internal coefs into the other-key type; rescan terminal
    paths. Verify that the chosen internal candidates don't shift the terminal PES.
    """
    stage = Path(run_root) / "04_verification" / "phase3"
    stage.mkdir(parents=True, exist_ok=True)
    src_data = Path(run_root) / "00_inputs" / "molecule.data"
    paths = family_paths(terminal_family, manifest)
    internal_family = next(f for f in candidates if f != terminal_family)

    specs = []
    for w in phase2_winners:
        cidx = w["candidate_idx"]
        occo_coefs = next(c["coeffs"] for c in candidates[internal_family]
                          if c["scan"] == w["scan"] and c["half"] == w["half"])
        for scan_name, meta in paths:
            sub = stage / f"occo_c{cidx:02d}_{w['scan']}_half{w['half']}__on_{scan_name}"
            sub.mkdir(exist_ok=True)
            data_file = sub / "molecule.data"
            build_data_with_candidate(
                src_data, data_file,
                focal_quad=terminal_q,
                candidate_coefs=terminal_winner_coefs,
                other_family_coefs=occo_coefs,
                all_key_quads=key_quads,
                xyz_path=meta.get("xyz_path"), frame_index=0,
            )
            topo = json.loads((Path(run_root)/"00_inputs"/"topology.json").read_text())
            all_bb = [tuple(q) for q in topo["structure"].get("heavy_atom_backbone_dihedrals", key_quads)]
            other_targets = compute_other_restraints(data_file, terminal_q, all_bb)
            write_scan_inputs(sub, "molecule.data", scan_atoms=terminal_q,
                              T_init=T_init, K_max=K_max, box_size=box_size,
                              name=f"xcheck_occo_c{cidx:02d}_{scan_name}",
                              other_restraints=other_targets,
                              keep_other_restraints_at_T0=True)
            specs.append({"phase": 3, "candidate_idx": cidx,
                          "family": "crosscheck",
                          "scan": w["scan"], "half": w["half"], "N": w["N"],
                          "rmse_full_fit": w.get("rmse_full_fit", 0.0),
                          "dihedral": list(terminal_q),
                          "scan_name": scan_name, "dir": str(sub.resolve())})
    (stage / "submit_specs.json").write_text(json.dumps({"specs": specs}, indent=2))
    print(f"[phase 3 prepare] {len(specs)} scan dirs ready in {stage}")


def collect_phase3(run_root, dft_repaired_dir, phase1_top_pes_per_path):
    """Phase 3 collect: per (OCCO winner, terminal path), compute RMSE vs DFT and
    max|diff| vs phase1-top-1 PES on the same path. Plot overlays.
    """
    stage = Path(run_root) / "04_verification" / "phase3"
    plots_dir = stage / "plots"; plots_dir.mkdir(exist_ok=True)
    specs = json.loads((stage / "submit_specs.json").read_text())["specs"]

    def bin10(a): r = round(a / 10) * 10; return 0.0 if r >= 360 else r
    def load_lmp(p):
        raw = parse_new_txt(p)
        pts = sorted((a % 360.0, e) for a, e in raw)
        e0 = min(e for _, e in pts); pts = [(a, e - e0) for a, e in pts]
        d = {}
        for a, e in pts:
            k = bin10(a)
            if k not in d: d[k] = e
        return d
    def load_dft(scan):
        rows = []
        path = Path(dft_repaired_dir) / f"{scan}_pes.csv"
        if not path.exists(): path = Path(dft_repaired_dir) / f"{scan}.csv"
        with open(path) as f:
            for r in csv.DictReader(f):
                try:
                    rows.append((float(r.get("angle_deg") or r.get("constraint_angle_deg")) % 360.0,
                                 float(r.get("E_kcal_per_mol_rel_global") or r.get("E_kcal_per_mol"))))
                except (KeyError, ValueError, TypeError):
                    continue
        rows.sort(); e0 = min(e for _, e in rows)
        d = {}
        for a, e in rows:
            k = bin10(a)
            if k not in d: d[k] = e - e0
        return d

    by_path = {}
    for s in specs:
        by_path.setdefault(s["scan_name"], []).append(s)

    summary, cmap = [], ["#d62728", "#2ca02c", "#9467bd", "#ff7f0e", "#8c564b", "#e377c2"]
    for scan, ss in by_path.items():
        dft = load_dft(scan)
        p1 = phase1_top_pes_per_path[scan]
        common = sorted(set(dft) & set(p1))
        p1_rmse = float(np.sqrt(np.mean([(dft[a] - p1[a]) ** 2 for a in common])))
        fig, ax = plt.subplots(figsize=(12, 6))
        ax.plot([a for a in common], [dft[a] for a in common], "o-",
                color="#1f77b4", lw=2.5, ms=7, label="DFT")
        ax.plot([a for a in common], [p1[a] for a in common], "s-",
                color="#000000", lw=2.0, ms=5,
                label=f"phase1 top (other family = 0)  RMSE={p1_rmse:.3f}")
        for i, s in enumerate(sorted(ss, key=lambda x: x["candidate_idx"])):
            lmp = load_lmp(Path(s["dir"]) / "new.txt")
            comm = sorted(set(dft) & set(lmp))
            rmse_dft = float(np.sqrt(np.mean([(dft[a] - lmp[a]) ** 2 for a in comm])))
            diff_p1 = max(abs(lmp[a] - p1[a]) for a in sorted(set(p1) & set(lmp)))
            summary.append({"path": scan, "candidate_idx": s["candidate_idx"],
                            "internal_scan": s["scan"], "internal_half": s["half"],
                            "rmse_vs_dft": rmse_dft, "max_diff_vs_phase1": diff_p1})
            ax.plot([a for a in comm], [lmp[a] for a in comm], "^--", lw=1.6, ms=5,
                    color=cmap[i % len(cmap)],
                    label=f"+internal c{s['candidate_idx']:02d} {s['scan']}_h{s['half']} "
                          f"RMSE={rmse_dft:.3f} |Δp1|={diff_p1:.2f}")
        ax.set_xlabel("scanned dihedral (deg)", fontsize=12)
        ax.set_ylabel("PE rel to min (kcal/mol)", fontsize=12)
        ax.set_title(f"Phase 3 crosscheck — terminal scan {scan}", fontsize=13, fontweight="bold")
        ax.set_xlim(0, 360); ax.grid(True, ls=":", alpha=0.4); ax.legend(loc="best", fontsize=9)
        plt.tight_layout()
        op = plots_dir / f"phase3_crosscheck_{scan}.png"
        plt.savefig(op, dpi=300, bbox_inches="tight"); plt.close(fig)
        mirror_plot(op, run_root)

    (stage / "summary.json").write_text(json.dumps(summary, indent=2))
    return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-root", required=True)
    ap.add_argument("--mode", choices=["prepare", "submit", "collect", "auto"],
                    default="auto")
    ap.add_argument("--phase", type=int, choices=[1, 2, 3, 0], default=0)
    ap.add_argument("--no-interactive", action="store_true")
    args = ap.parse_args()

    run_root = Path(args.run_root)
    manifest = load_manifest(run_root)
    key_quads = [tuple(q) for q in manifest["key_dihedrals"]]
    src_data = Path(run_root) / "00_inputs" / "molecule.data"

    ordered = order_terminal_first(key_quads, src_data)
    terminal_q = ordered[0]
    internal_q = ordered[-1] if len(ordered) > 1 else None
    terminal_family = family_label(terminal_q, manifest)
    internal_family = family_label(internal_q, manifest) if internal_q else None
    print(f"[verification] terminal family: {terminal_family} (atoms {terminal_q})")
    if internal_family:
        print(f"[verification] internal family: {internal_family} (atoms {internal_q})")

    candidates = json.loads((run_root / "Fitting" / "candidates.json").read_text())
    dft_repaired_dir = run_root / "00_inputs" / "dft_scans_repaired"

    # ── PHASE 1 ──────────────────────────────────────────────────────────────
    if args.phase in (0, 1):
        term_cands = candidates.get(terminal_family, [])
        if not term_cands:
            sys.exit(f"ERROR: no candidates for terminal family {terminal_family}")
        if args.mode in ("prepare", "auto"):
            prepare_phase(args.run_root, 1, term_cands, terminal_family, key_quads,
                          other_family_coefs=None, manifest=manifest)
        if args.mode in ("submit", "auto"):
            submit_phase(args.run_root, 1)
        if args.mode == "auto":
            wait_phase(args.run_root, 1)
        if args.mode in ("collect", "auto"):
            rows = collect_phase(args.run_root, 1, dft_repaired_dir)
            summary = [f"Phase 1 — {terminal_family} ranking (best max_RMSE = {rows[0]['max_rmse']:.3f})"]
            for r in rows:
                tag = "★ WINNER" if r["is_winner"] else "      "
                summary.append(f"  {tag} c{r['candidate_idx']:02d}  {r['scan']} half_{r['half']}  N={r['N']}  max_RMSE={r['max_rmse']:.3f}")
            if not pause_gate(f"Stage 04 — Phase 1 ({terminal_family}) verification",
                              summary,
                              run_root / "04_verification" / "phase1" / "plots",
                              run_root / "04_verification" / "phase1" / "ranking.json",
                              interactive=not args.no_interactive):
                sys.exit("Halted by user at Phase 1 gate.")

    # ── PHASE 2 ──────────────────────────────────────────────────────────────
    if args.phase in (0, 2) and internal_q is not None:
        phase1_rows = json.loads((run_root / "04_verification" / "phase1" / "ranking.json").read_text())
        winner_term = phase1_rows[0]
        term_coefs = next(c["coeffs"] for c in candidates[terminal_family]
                          if c["scan"] == winner_term["scan"] and c["half"] == winner_term["half"])

        int_cands = candidates.get(internal_family, [])
        if not int_cands:
            sys.exit(f"ERROR: no candidates for internal family {internal_family}")
        if args.mode in ("prepare", "auto"):
            prepare_phase(args.run_root, 2, int_cands, internal_family, key_quads,
                          other_family_coefs=term_coefs, manifest=manifest)
        if args.mode in ("submit", "auto"):
            submit_phase(args.run_root, 2)
        if args.mode == "auto":
            wait_phase(args.run_root, 2)
        if args.mode in ("collect", "auto"):
            rows = collect_phase(args.run_root, 2, dft_repaired_dir)
            summary = [f"Phase 2 — {internal_family} ranking (best max_RMSE = {rows[0]['max_rmse']:.3f})"]
            for r in rows:
                tag = "★ WINNER" if r["is_winner"] else "      "
                summary.append(f"  {tag} c{r['candidate_idx']:02d}  {r['scan']} half_{r['half']}  N={r['N']}  max_RMSE={r['max_rmse']:.3f}")
            if not pause_gate(f"Stage 04 — Phase 2 ({internal_family}) verification",
                              summary,
                              run_root / "04_verification" / "phase2" / "plots",
                              run_root / "04_verification" / "phase2" / "ranking.json",
                              interactive=not args.no_interactive):
                sys.exit("Halted by user at Phase 2 gate.")

    # ── PHASE 3 (crosscheck) ─────────────────────────────────────────────────
    # Plug top-1 terminal winner + each internal winner, rescan terminal paths.
    # Validates that the chosen internal coefs don't shift the terminal PES.
    if args.phase in (0, 3) and internal_q is not None:
        phase1_rows = json.loads((run_root / "04_verification" / "phase1" / "ranking.json").read_text())
        phase2_rows = json.loads((run_root / "04_verification" / "phase2" / "ranking.json").read_text())
        winner_term = phase1_rows[0]
        term_coefs = next(c["coeffs"] for c in candidates[terminal_family]
                          if c["scan"] == winner_term["scan"] and c["half"] == winner_term["half"])
        phase2_winners = [r for r in phase2_rows if r["is_winner"]]

        if args.mode in ("prepare", "auto"):
            prepare_phase3(args.run_root, phase2_winners, term_coefs, terminal_q,
                           terminal_family, key_quads, manifest, candidates)
        if args.mode in ("submit", "auto"):
            submit_phase(args.run_root, 3)
        if args.mode == "auto":
            wait_phase(args.run_root, 3)
        if args.mode in ("collect", "auto"):
            # Build phase1 top-1 PES per terminal path from existing phase1 scans
            phase1_specs = json.loads((run_root / "04_verification" / "phase1" / "submit_specs.json").read_text())["specs"]
            top_idx = winner_term["candidate_idx"]
            def _bin10(a): r=round(a/10)*10; return 0.0 if r>=360 else r
            def _load_top(p):
                raw = parse_new_txt(p)
                pts = sorted((a%360.0, e) for a,e in raw)
                e0 = min(e for _,e in pts); pts = [(a, e-e0) for a,e in pts]
                d = {}
                for a,e in pts:
                    k = _bin10(a)
                    if k not in d: d[k]=e
                return d
            phase1_top_pes = {s["scan_name"]: _load_top(Path(s["dir"]) / "new.txt")
                              for s in phase1_specs if s["candidate_idx"] == top_idx}
            rows = collect_phase3(args.run_root, dft_repaired_dir, phase1_top_pes)
            summary = [f"Phase 3 crosscheck — {len(rows)} (winner, path) combinations:"]
            for r in rows:
                summary.append(f"  c{r['candidate_idx']:02d} {r['internal_scan']}_h{r['internal_half']} on {r['path']}:  RMSE vs DFT={r['rmse_vs_dft']:.3f}  max|Δ vs phase1|={r['max_diff_vs_phase1']:.3f}")
            if not pause_gate(f"Stage 04 — Phase 3 crosscheck (internal winners → terminal rescan)",
                              summary,
                              run_root / "04_verification" / "phase3" / "plots",
                              run_root / "04_verification" / "phase3" / "summary.json",
                              interactive=not args.no_interactive):
                sys.exit("Halted by user at Phase 3 gate.")

    # ── Final winners.json ── only when both phases' ranking.json exist ─────
    p1_path = run_root / "04_verification" / "phase1" / "ranking.json"
    p2_path = run_root / "04_verification" / "phase2" / "ranking.json"
    if not p1_path.exists() or (internal_q is not None and not p2_path.exists()):
        print(f"[verification] partial run done; rerun without --phase/--mode restrictions to finalize winners.json")
        return
    p1 = json.loads(p1_path.read_text())
    win = {terminal_family: [r for r in p1 if r["is_winner"]]}
    if internal_q is not None:
        p2 = json.loads((run_root / "04_verification" / "phase2" / "ranking.json").read_text())
        win[internal_family] = [r for r in p2 if r["is_winner"]]
        win["_terminal_used_for_phase2"] = p1[0]
    (run_root / "04_verification" / "winners.json").write_text(json.dumps(win, indent=2, default=str))

    write_report(run_root / "04_verification", "Stage 04 — Verification",
        [
            ("Algorithm",
             "Two-phase LAMMPS replay. Phase 1: plug each terminal-family candidate "
             "into the data file, replay all paths in the terminal family, compute "
             "max RMSE across paths. Winners = candidates within "
             f"{CONFIG['WINNER_TOL_KCAL']:.2f} kcal/mol of the best max RMSE. "
             "Phase 2: plug the top-1 terminal winner + each internal candidate, "
             "replay all internal paths, rank same way."),
            ("Terminal family", f"{terminal_family} (atoms {terminal_q})"),
            ("Internal family", f"{internal_family} (atoms {internal_q})" if internal_family else "—"),
            ("Outputs",
             "- `phase1/ranking.json` + `plots/phase1_ranking.png`\n"
             "- `phase2/ranking.json` + `plots/phase2_ranking.png`\n"
             "- `winners.json` — top candidates per family"),
        ])
    print("[verification] DONE. winners.json written.")


if __name__ == "__main__":
    main()
