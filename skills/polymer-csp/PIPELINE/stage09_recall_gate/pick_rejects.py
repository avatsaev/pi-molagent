#!/usr/bin/env python3
"""pick_rejects.py — choose the adversarial sample the recall gate will try to fail with.

The recall gate asks: did the OPLS screen throw away a TRUE low-energy polymorph?
To answer that we must VASP-relax structures the screen REJECTED (rank > top-N).
Relaxing all of them is unaffordable, so we sample ADVERSARIALLY — the rejects most
likely to expose a miss, not a random draw:

  1. NEAR-MISSES  — the lowest-e_at rejects, just below the top-N cut. If the OPLS
     ranker is slightly miscalibrated, the missed winner is here.
  2. DENSEST + SPARSEST per energy window — OPLS's known failure mode is packing
     density (vdW/electrostatics balance), so we probe both extremes across the
     whole rejected energy range, where DFT is most likely to disagree.
  3. GARBAGE control — the single worst-e_at reject. A negative control: if THIS
     comes back below the fail bar, the funnel (or the parse) is broken, not subtle.

Pure stdlib -> login-safe (RULE #0).

Input : <workdir>/05_opls_screen/{leaderboard.csv,topN.csv}
Output: <workdir>/09_recall_gate/rejects.csv  (same columns as 06_dedupe/distinct.csv,
        so run_vasp.py --tier loose --input <it> --outdir 09_recall_gate/vasp_loose
        consumes it directly)
"""
import argparse
import csv
import os
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--n-near", type=int, default=5,
                    help="near-miss rejects just below the cut (default 5)")
    ap.add_argument("--windows", type=int, default=5,
                    help="energy windows for the densest/sparsest probe (default 5)")
    args = ap.parse_args()
    wd = os.path.realpath(args.workdir)

    lb_csv = os.path.join(wd, "05_opls_screen", "leaderboard.csv")
    tn_csv = os.path.join(wd, "05_opls_screen", "topN.csv")
    for p in (lb_csv, tn_csv):
        if not os.path.exists(p):
            sys.exit(f"missing {p} — run 06_rank_opls.py first")

    top_gids = {r["gid"] for r in csv.DictReader(open(tn_csv))}
    rejects = [r for r in csv.DictReader(open(lb_csv)) if r["gid"] not in top_gids]
    if not rejects:
        sys.exit("no rejects below the top-N cut — nothing for the recall gate to "
                 "falsify (top-N covers the whole leaderboard; widen the screen "
                 "or shrink --topn)")
    rejects.sort(key=lambda r: float(r["e_at"]))  # ascending: near-misses first

    picked, why = {}, {}

    def take(row, reason):
        g = row["gid"]
        if g not in picked:
            picked[g] = row
            why[g] = reason

    # 1. near-misses — the most adversarial rejects
    for r in rejects[:args.n_near]:
        take(r, "near-miss")

    # 2. densest + sparsest per energy window
    W = max(1, args.windows)
    n = len(rejects)
    for i in range(W):
        lo, hi = i * n // W, (i + 1) * n // W
        win = [r for r in rejects[lo:hi] if r.get("DENSITY")]
        if not win:
            continue
        take(max(win, key=lambda r: float(r["DENSITY"])), f"densest_w{i}")
        take(min(win, key=lambda r: float(r["DENSITY"])), f"sparsest_w{i}")

    # 3. garbage negative control — the worst reject on the board
    take(rejects[-1], "garbage_control")

    out_dir = os.path.join(wd, "09_recall_gate")
    os.makedirs(out_dir, exist_ok=True)
    out_csv = os.path.join(out_dir, "rejects.csv")
    fields = [k for k in rejects[0] if k != "rank"] + ["pick_reason"]
    rows = sorted(picked.values(), key=lambda r: float(r["e_at"]))
    with open(out_csv, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({**r, "pick_reason": why[r["gid"]]})

    print(f"  {len(rejects)} rejects below cut -> picked {len(rows)} adversarial "
          f"-> {out_csv}")
    for r in rows:
        print(f"    {r['gid']:<40s} e_at={float(r['e_at']):.4f}  "
              f"rho={r.get('DENSITY','-')[:6]:<6s}  [{why[r['gid']]}]")


if __name__ == "__main__":
    main()
