#!/usr/bin/env python3
"""06_rank_opls.py — OPLS per-atom-energy leaderboard from harvested LAMMPS results.

The ONLY validated cheap ranker (Test 04/16: rho(e_at, VASP) ~ 0.98). e_at = PE / n_atoms
makes Z=1 and Z=2 cells directly comparable, so the leaderboard mixes cell sizes safely.

RULE #2: this does NOT touch the validated 05_harvest.py. It reads the harvest output
(04_lammps/results.csv) plus the jobs manifest, joins n_atoms from each struct's
relaxed.data header, and writes a ranked leaderboard + a generous top-N for dedupe->VASP.

Critic C1 guard: results.csv carries PE but NOT n_atoms; n_atoms is read per-struct from
the relaxed.data header ("<N> atoms"). If a struct's relaxed.data is missing we skip it
and count it, rather than silently dropping to a wrong e_at.

Pure stdlib, single-threaded, login-safe (RULE #0).

Usage:
  06_rank_opls.py <workdir> [--topn 200] [--min 60] [--max 400]
Output:
  <workdir>/05_opls_screen/leaderboard.csv   (all ranked, ascending e_at)
  <workdir>/05_opls_screen/topN.csv          (generous top-N handed to dedupe)
"""
import argparse
import csv
import json
import os
import re
import sys

RE_ATOMS = re.compile(r"^\s*(\d+)\s+atoms\b")


def read_natoms(relaxed_data_path):
    """n_atoms from a LAMMPS data-file header line '<N> atoms'."""
    with open(relaxed_data_path) as fh:
        for line in fh:
            m = RE_ATOMS.match(line)
            if m:
                return int(m.group(1))
            if line.strip().startswith(("Masses", "Atoms")):
                break
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--topn", type=int, default=200,
                    help="generous top-N handed to dedupe (default 200)")
    ap.add_argument("--min", type=int, default=60,
                    help="gate: warn if fewer than this many ranked structs")
    ap.add_argument("--max", type=int, default=600,
                    help="gate: warn if top-N would exceed this (dedupe/VASP budget)")
    args = ap.parse_args()

    workdir = os.path.realpath(args.workdir)
    results_csv = os.path.join(workdir, "04_lammps", "results.csv")
    manifest_path = os.path.join(workdir, "04_lammps", "jobs", "manifest.json")

    if not os.path.exists(results_csv):
        sys.exit(f"missing {results_csv} — run 05_harvest.py first")
    manifest = json.load(open(manifest_path))
    job_dir = {(j["protocol"], j["method"], j["cell"]): j["job_dir"] for j in manifest}

    rows = list(csv.DictReader(open(results_csv)))
    ranked, skipped = [], []
    for r in rows:
        pe = r.get("PE")
        if pe in (None, "", "None"):
            skipped.append((r, "no PE"))
            continue
        jd = job_dir.get((r["protocol"], r["method"], r["cell"]))
        if jd is None:
            skipped.append((r, "no job_dir in manifest"))
            continue
        rdata = os.path.join(jd, r["struct"], "relaxed.data")
        if not os.path.exists(rdata):
            skipped.append((r, "no relaxed.data"))
            continue
        n = read_natoms(rdata)
        if not n:
            skipped.append((r, "no atom count"))
            continue
        e_at = float(pe) / n
        ranked.append({
            "gid": f'{r["protocol"]}_{r["method"]}_{r["cell"]}_{r["struct"]}',
            "protocol": r["protocol"], "method": r["method"],
            "cell": r["cell"], "struct": r["struct"],
            "n_atoms": n, "PE": float(pe), "e_at": e_at,
            "VOL": r.get("VOL"), "DENSITY": r.get("DENSITY"),
            "relaxed_data": rdata,
        })

    ranked.sort(key=lambda x: x["e_at"])

    out_dir = os.path.join(workdir, "05_opls_screen")
    os.makedirs(out_dir, exist_ok=True)
    lb_path = os.path.join(out_dir, "leaderboard.csv")
    topn_path = os.path.join(out_dir, "topN.csv")
    fields = ["rank", "gid", "protocol", "method", "cell", "struct",
              "n_atoms", "PE", "e_at", "VOL", "DENSITY", "relaxed_data"]

    def write_csv(path, subset):
        with open(path, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=fields)
            w.writeheader()
            for i, row in enumerate(subset, 1):
                w.writerow({"rank": i, **row})

    write_csv(lb_path, ranked)
    topn = ranked[:args.topn]
    write_csv(topn_path, topn)

    print(f"  ranked {len(ranked)} structs; skipped {len(skipped)}")
    print(f"  leaderboard -> {lb_path}")
    print(f"  top-{len(topn)} -> {topn_path}")
    if ranked:
        best, worst = ranked[0], ranked[-1]
        print(f"  best  e_at = {best['e_at']:.4f} eV/atom ({best['gid']})")
        print(f"  cut   e_at = {topn[-1]['e_at']:.4f} eV/atom (rank {len(topn)})")
        print(f"  worst e_at = {worst['e_at']:.4f} eV/atom")

    # Range gate (Stage 05 auto-proceeds unless top-N is out of range).
    if len(ranked) < args.min:
        print(f"  [GATE] only {len(ranked)} ranked (< --min {args.min}); "
              f"LAMMPS yield low — inspect before VASP", file=sys.stderr)
    if len(topn) > args.max:
        print(f"  [GATE] top-N {len(topn)} > --max {args.max}; "
              f"tighten --topn to protect VASP budget", file=sys.stderr)
    if skipped:
        by_reason = {}
        for _, why in skipped:
            by_reason[why] = by_reason.get(why, 0) + 1
        print(f"  skipped breakdown: {by_reason}", file=sys.stderr)


if __name__ == "__main__":
    main()
