#!/usr/bin/env python3
"""05_ordering_test.py — cross-path energetic ordering check.

For each combination of (terminal_family_winner, internal_family_winner) from
04_verification.py, run LAMMPS scans of ALL rotational paths (terminal + internal
families) with BOTH families' coefs plugged in. Then generate per-family
overlay plots showing all rotational paths in kcal/mol, both for DFT and for each
LAMMPS combination. Rank paths by their global minimum energy and check whether
the LAMMPS ordering matches the DFT ordering.

Reuses Phase 2 (internal-family scans with top-1 terminal plugged) and Phase 3
(terminal-family scans with top-1 terminal + each internal winner plugged) where
available, so only the (non-top-1 terminal, internal-winner) combos need new sims.

Outputs: 05_Ordering_test/
  - scans/cocc_c<i>__occo_c<j>/on_<path>/     LAMMPS scan dirs (new combos only)
  - plots/DFT_<family>_ordering.png            DFT all-paths overlay (per family)
  - plots/LAMMPS_<combo>__<family>.png         per-combo all-paths overlay
  - ordering.json                              per-combo path orderings vs DFT
  - REPORT.md
"""
import argparse
import csv
import json
import os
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


CONFIG = {"POLL_INTERVAL_S": 30}
SECTIONS = {"Masses", "Pair Coeffs", "Bond Coeffs", "Angle Coeffs", "Dihedral Coeffs",
            "Improper Coeffs", "Atoms", "Velocities", "Bonds", "Angles", "Dihedrals", "Impropers"}


def load_manifest(run_root):
    return json.loads((Path(run_root) / "MANIFEST.json").read_text())


def family_label(q, manifest):
    for name, meta in manifest.get("paths_meta", {}).items():
        if tuple(meta.get("scanned_atoms", [])) == tuple(q):
            return meta.get("family", "-".join(map(str, q)))
    return "-".join(map(str, q))


def family_paths(family, manifest):
    out, seen = [], set()
    for name, meta in manifest.get("paths_meta", {}).items():
        if meta.get("family") != family: continue
        key = name.removesuffix("_pes")
        if key in seen: continue
        seen.add(key); out.append((key, meta))
    return out


def parse_heavy_neighbors(data_path):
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
    return sorted(key_dihedrals,
                   key=lambda q: min(len(nbr.get(q[0], [])), len(nbr.get(q[3], []))))


def build_data_with_both(src_data, dst_data, terminal_q, internal_q,
                          terminal_coefs, internal_coefs, all_key_quads,
                          xyz_path, frame_index=0):
    """Zero all dihedral types through key central bonds (= stage 02 baseline),
    then plug terminal_coefs into terminal type and internal_coefs into internal type.
    Replace atom xyz with DFT step-N from xyz_path.
    """
    import tempfile
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".data")
    tmp.close()
    try:
        zero_dihedral_types_through_bonds(src_data, tmp.name, list(all_key_quads))
        new_coeffs = dict(parse_dihedral_coeffs(tmp.name))
        t_type = find_dihedral_type_for_atoms(tmp.name, tuple(terminal_q))
        i_type = find_dihedral_type_for_atoms(tmp.name, tuple(internal_q))
        if t_type is None or i_type is None:
            raise RuntimeError(f"Could not resolve dihedral types for {terminal_q}/{internal_q}")
        new_coeffs[t_type] = list(terminal_coefs)
        new_coeffs[i_type] = list(internal_coefs)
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


def compute_other_restraints(data_path, scanned_quad, all_bb_quads):
    atoms = parse_atoms(data_path)
    out = []
    for q in all_bb_quads:
        if tuple(q) == tuple(scanned_quad) or tuple(q) == tuple(reversed(scanned_quad)):
            continue
        try:
            p = [atoms[a][2:] for a in q]
            out.append((tuple(q), compute_dihedral(*p)))
        except KeyError:
            continue
    return out


def existing_lmp_dir(run_root, cocc_widx, occo_widx, path_name, family, top_cocc_idx,
                      terminal_family):
    """Locate an existing new.txt from phase 2 (internal-family scans) or phase 3
    (terminal-family scans) for the (top-1 cocc, occo) combination. Returns dir or None."""
    if cocc_widx != top_cocc_idx:
        return None
    rr = Path(run_root)
    if family == terminal_family:
        # phase 3 dirs: occo_c{idx}_<scan>_half<H>__on_<path>
        # Also accept legacy 'crosscheck/' (pre-Phase-3-integration) directory.
        for parent_name in ("phase3", "crosscheck"):
            parent = rr / "04_verification" / parent_name
            if not parent.exists(): continue
            for d in parent.iterdir():
                if (d.is_dir() and d.name.startswith(f"occo_c{occo_widx:02d}_")
                        and d.name.endswith(f"__on_{path_name}")):
                    if (d / "new.txt").exists(): return d
    else:
        # phase 2 dirs: c{idx}_<scan>_half<H>__on_<path>
        parent = rr / "04_verification" / "phase2"
        if parent.exists():
            for d in parent.iterdir():
                if (d.is_dir() and d.name.startswith(f"c{occo_widx:02d}_")
                        and d.name.endswith(f"__on_{path_name}")):
                    if (d / "new.txt").exists(): return d
    return None


def prepare(run_root, cocc_winners, occo_winners, candidates, terminal_q, internal_q,
            terminal_family, internal_family, all_key_quads, manifest,
            top_cocc_idx, T_init=20.0, K_max=500.0, box_size=50.0):
    stage = Path(run_root) / "05_Ordering_test"
    scans_dir = stage / "scans"
    scans_dir.mkdir(parents=True, exist_ok=True)
    src_data = Path(run_root) / "00_inputs" / "molecule.data"
    topology = json.loads((Path(run_root) / "00_inputs" / "topology.json").read_text())
    all_bb = [tuple(q) for q in topology["structure"].get("heavy_atom_backbone_dihedrals", all_key_quads)]

    cocc_paths = family_paths(terminal_family, manifest)
    occo_paths = family_paths(internal_family, manifest)
    all_paths = ([(p, terminal_q, terminal_family) for p in cocc_paths]
                  + [(p, internal_q, internal_family) for p in occo_paths])

    new_specs, all_specs = [], []
    for cw in cocc_winners:
        cocc_coefs = next(c["coeffs"] for c in candidates[terminal_family]
                           if c["scan"] == cw["scan"] and c["half"] == cw["half"])
        for ow in occo_winners:
            occo_coefs = next(c["coeffs"] for c in candidates[internal_family]
                              if c["scan"] == ow["scan"] and c["half"] == ow["half"])
            combo_label = f"cocc_c{cw['candidate_idx']:02d}__occo_c{ow['candidate_idx']:02d}"
            for (scan_name, meta), focal_q, family in all_paths:
                reuse = existing_lmp_dir(run_root, cw["candidate_idx"], ow["candidate_idx"],
                                          scan_name, family, top_cocc_idx, terminal_family)
                if reuse is not None:
                    all_specs.append({"combo_label": combo_label,
                                       "cocc_idx": cw["candidate_idx"],
                                       "occo_idx": ow["candidate_idx"],
                                       "scan_name": scan_name, "family": family,
                                       "dir": str(reuse.resolve()), "reused": True})
                    continue
                sub = scans_dir / combo_label / f"on_{scan_name}"
                sub.mkdir(parents=True, exist_ok=True)
                data_file = sub / "molecule.data"
                build_data_with_both(src_data, data_file, terminal_q, internal_q,
                                      cocc_coefs, occo_coefs, all_key_quads,
                                      xyz_path=meta.get("xyz_path"), frame_index=0)
                other_targets = compute_other_restraints(data_file, focal_q, all_bb)
                write_scan_inputs(sub, "molecule.data", scan_atoms=focal_q,
                                  T_init=T_init, K_max=K_max, box_size=box_size,
                                  name=f"ord_{combo_label}_{scan_name}",
                                  other_restraints=other_targets,
                                  keep_other_restraints_at_T0=True)
                spec = {"combo_label": combo_label,
                        "cocc_idx": cw["candidate_idx"], "occo_idx": ow["candidate_idx"],
                        "scan_name": scan_name, "family": family,
                        "dir": str(sub.resolve()), "reused": False}
                new_specs.append(spec); all_specs.append(spec)
    (stage / "submit_specs.json").write_text(json.dumps({"specs": new_specs}, indent=2))
    (stage / "all_specs.json").write_text(json.dumps({"specs": all_specs}, indent=2))
    print(f"[prepare] {len(new_specs)} new scan dirs; {len(all_specs) - len(new_specs)} reused from phase 2/3")


def submit(run_root):
    stage = Path(run_root) / "05_Ordering_test"
    specs = json.loads((stage / "submit_specs.json").read_text())["specs"]
    job_ids = []
    for s in specs:
        out = subprocess.run(["sbatch", "submit.slurm"], cwd=s["dir"],
                              capture_output=True, text=True)
        if out.returncode != 0:
            print(f"[submit ERROR] {s['dir']}: {out.stderr.strip()}"); continue
        job_ids.append({**s, "job_id": out.stdout.strip().split()[-1]})
    (stage / "job_ids.json").write_text(json.dumps(job_ids, indent=2))
    print(f"[submit] {len(job_ids)} jobs queued")


def wait(run_root):
    stage = Path(run_root) / "05_Ordering_test"
    jp = stage / "job_ids.json"
    if not jp.exists():
        return
    jobs = json.loads(jp.read_text())
    pending = {j["job_id"] for j in jobs}
    while pending:
        out = subprocess.run(["squeue", "-h", "-o", "%i", "-u", subprocess.getoutput("whoami")],
                              capture_output=True, text=True)
        running = set(out.stdout.strip().split())
        pending = pending & running
        if pending:
            print(f"[wait] {len(pending)} jobs still running...")
            time.sleep(CONFIG["POLL_INTERVAL_S"])


def bin10(a):
    r = round(a / 10) * 10
    return 0.0 if r >= 360 else r


def load_lmp_raw(p):
    """LAMMPS PE per angle, RAW (no normalization — for cross-path ranking)."""
    raw = parse_new_txt(p)
    pts = sorted((a % 360.0, e) for a, e in raw)
    d = {}
    for a, e in pts:
        k = bin10(a)
        if k not in d: d[k] = e
    return d


def load_dft_global(scan, dft_repaired_dir):
    """DFT PE per angle in E_kcal_per_mol_rel_global (path's energies on common scale)."""
    path = Path(dft_repaired_dir) / f"{scan}_pes.csv"
    if not path.exists():
        path = Path(dft_repaired_dir) / f"{scan}.csv"
    rows = []
    with open(path) as f:
        for r in csv.DictReader(f):
            try:
                rows.append((float(r.get("angle_deg") or r.get("constraint_angle_deg")) % 360.0,
                             float(r.get("E_kcal_per_mol_rel_global") or r.get("E_kcal_per_mol"))))
            except (KeyError, ValueError, TypeError):
                continue
    rows.sort()
    d = {}
    for a, e in rows:
        k = bin10(a)
        if k not in d: d[k] = e
    return d


def plot_family_overlay(family, paths_data, colors, out_path, title):
    fig, ax = plt.subplots(figsize=(12, 6))
    for i, (name, pes) in enumerate(paths_data.items()):
        if not pes: continue
        angles = sorted(pes.keys())
        e_min = min(pes.values())
        ax.plot(angles, [pes[a] for a in angles], "o-", lw=2.0, ms=5,
                color=colors[i % len(colors)],
                label=f"{name}  (min={e_min:.2f} kcal/mol)")
    ax.set_xlabel("scanned dihedral (deg)", fontsize=12)
    ax.set_ylabel("PE (kcal/mol, common reference)", fontsize=12)
    ax.set_title(title, fontsize=13, fontweight="bold")
    ax.set_xlim(0, 360); ax.grid(True, ls=":", alpha=0.4)
    ax.legend(loc="best", fontsize=10)
    plt.tight_layout(); plt.savefig(out_path, dpi=300, bbox_inches="tight"); plt.close(fig)


def collect(run_root, dft_repaired_dir, terminal_family, internal_family, manifest):
    stage = Path(run_root) / "05_Ordering_test"
    plots = stage / "plots"; plots.mkdir(exist_ok=True)
    all_specs = json.loads((stage / "all_specs.json").read_text())["specs"]
    cocc_paths = [p[0] for p in family_paths(terminal_family, manifest)]
    occo_paths = [p[0] for p in family_paths(internal_family, manifest)]
    cmap = ["#1f77b4", "#d62728", "#2ca02c", "#ff7f0e", "#9467bd", "#8c564b"]

    # DFT reference plots (2)
    dft_term = {p: load_dft_global(p, dft_repaired_dir) for p in cocc_paths}
    dft_int = {p: load_dft_global(p, dft_repaired_dir) for p in occo_paths}
    plot_family_overlay(terminal_family, dft_term, cmap,
                         plots / f"DFT_{terminal_family}_ordering.png",
                         f"DFT — {terminal_family} all rotational paths")
    plot_family_overlay(internal_family, dft_int, cmap,
                         plots / f"DFT_{internal_family}_ordering.png",
                         f"DFT — {internal_family} all rotational paths")
    mirror_plot(plots / f"DFT_{terminal_family}_ordering.png", run_root)
    mirror_plot(plots / f"DFT_{internal_family}_ordering.png", run_root)

    def order_by_min(d):
        return sorted(d, key=lambda n: min(d[n].values()))

    dft_term_order = order_by_min(dft_term)
    dft_int_order = order_by_min(dft_int)

    # Group specs by combo
    by_combo = {}
    for s in all_specs:
        by_combo.setdefault(s["combo_label"], []).append(s)

    rankings = []
    for combo, ss in by_combo.items():
        term_data_raw, int_data_raw = {}, {}
        for s in ss:
            lmp = load_lmp_raw(Path(s["dir"]) / "new.txt")
            if s["family"] == terminal_family:
                term_data_raw[s["scan_name"]] = lmp
            else:
                int_data_raw[s["scan_name"]] = lmp

        # Anchor each FAMILY to its global-min-across-paths (= DFT convention).
        def family_anchor(family_data):
            if not family_data: return {}
            globmin = min(min(d.values()) for d in family_data.values())
            return {n: {a: e - globmin for a, e in d.items()} for n, d in family_data.items()}
        term_data = family_anchor(term_data_raw)
        int_data = family_anchor(int_data_raw)

        if term_data:
            plot_family_overlay(terminal_family, term_data, cmap,
                                 plots / f"LAMMPS_{combo}__{terminal_family}.png",
                                 f"LAMMPS — {combo} — {terminal_family}")
            mirror_plot(plots / f"LAMMPS_{combo}__{terminal_family}.png", run_root)
        if int_data:
            plot_family_overlay(internal_family, int_data, cmap,
                                 plots / f"LAMMPS_{combo}__{internal_family}.png",
                                 f"LAMMPS — {combo} — {internal_family}")
            mirror_plot(plots / f"LAMMPS_{combo}__{internal_family}.png", run_root)

        lmp_term_order = order_by_min(term_data) if term_data else []
        lmp_int_order = order_by_min(int_data) if int_data else []
        rankings.append({
            "combo": combo,
            "cocc_idx": ss[0]["cocc_idx"], "occo_idx": ss[0]["occo_idx"],
            "lmp_terminal_order": lmp_term_order, "dft_terminal_order": dft_term_order,
            "terminal_match": lmp_term_order == dft_term_order,
            "lmp_internal_order": lmp_int_order, "dft_internal_order": dft_int_order,
            "internal_match": lmp_int_order == dft_int_order,
        })

    rankings.sort(key=lambda r: (not r["terminal_match"], not r["internal_match"], r["combo"]))
    (stage / "ordering.json").write_text(json.dumps(rankings, indent=2))

    write_report(stage, "Stage 05 — Ordering test",
        [
            ("Algorithm",
             "For each (terminal-winner × internal-winner) combination, plug both coef "
             "sets and run LAMMPS scans of ALL rotational paths in BOTH families. "
             "Compute path ordering by sorting paths by per-path minimum PE. "
             "Compare LAMMPS ordering to DFT ordering."),
            ("Reference DFT path orderings",
             f"- {terminal_family}: {' < '.join(dft_term_order)}\n"
             f"- {internal_family}: {' < '.join(dft_int_order)}"),
            ("Per-combo ordering match",
             "\n".join(
                 f"- `{r['combo']}`: {terminal_family}={'✓' if r['terminal_match'] else '✗'} "
                 f"{internal_family}={'✓' if r['internal_match'] else '✗'}"
                 for r in rankings)),
            ("Outputs",
             "- `plots/DFT_<family>_ordering.png` — 2 DFT reference plots\n"
             f"- `plots/LAMMPS_<combo>__<family>.png` — {len(rankings)*2} LAMMPS overlays\n"
             "- `ordering.json` — full ranking per combo"),
        ])
    return rankings


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-root", required=True)
    ap.add_argument("--mode", choices=["prepare", "submit", "collect", "auto"], default="auto")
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

    candidates = json.loads((run_root / "Fitting" / "candidates.json").read_text())
    phase1 = json.loads((run_root / "04_verification" / "phase1" / "ranking.json").read_text())
    phase2 = json.loads((run_root / "04_verification" / "phase2" / "ranking.json").read_text())
    cocc_winners = [r for r in phase1 if r["is_winner"]]
    occo_winners = [r for r in phase2 if r["is_winner"]]
    top_cocc_idx = phase1[0]["candidate_idx"]
    print(f"[ordering] {len(cocc_winners)} {terminal_family} × {len(occo_winners)} "
          f"{internal_family} = {len(cocc_winners)*len(occo_winners)} combinations")

    dft_repaired_dir = run_root / "00_inputs" / "dft_scans_repaired"

    if args.mode in ("prepare", "auto"):
        prepare(args.run_root, cocc_winners, occo_winners, candidates,
                 terminal_q, internal_q, terminal_family, internal_family,
                 key_quads, manifest, top_cocc_idx)
    if args.mode in ("submit", "auto"):
        submit(args.run_root)
    if args.mode == "auto":
        wait(args.run_root)
    if args.mode in ("collect", "auto"):
        rankings = collect(args.run_root, dft_repaired_dir, terminal_family,
                            internal_family, manifest)
        n_pass = sum(1 for r in rankings if r["terminal_match"] and r["internal_match"])
        summary = [f"Ordering test — {len(rankings)} combos ({terminal_family} × {internal_family})",
                   f"  {n_pass}/{len(rankings)} match DFT ordering in BOTH families"]
        for r in rankings:
            tt = "✓" if r["terminal_match"] else "✗"
            ii = "✓" if r["internal_match"] else "✗"
            summary.append(f"  {r['combo']}: {terminal_family}={tt}  {internal_family}={ii}")
        if not pause_gate("Stage 05 — Ordering test", summary,
                           run_root / "05_Ordering_test" / "plots",
                           run_root / "05_Ordering_test" / "ordering.json",
                           interactive=not args.no_interactive):
            sys.exit("Halted by user at Ordering gate.")


if __name__ == "__main__":
    main()
