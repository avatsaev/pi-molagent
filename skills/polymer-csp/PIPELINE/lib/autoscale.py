#!/usr/bin/env python3
"""autoscale.py — size the funnel to the job budget from the valid backbone-cell count.

total LAMMPS jobs = N_cells * S_sidechains * P_protocols  must stay <= BUDGET.
Policy (matches the agreed sacrifice order): keep the defaults (50 sidechains x 5
protocols) if they fit; otherwise cut SIDECHAINS first down to a floor, then cut
PROTOCOLS from 5 toward a floor of 3, and only as a last resort cut sidechains below
the floor. Backbone cells are never reduced.

Reads  <workdir>/02_backbone/STATUS.json   (cell_count)
Writes <workdir>/02_backbone/autoscale.json (full decision, for OVERVIEW.md)
Prints "<S>\\t<protocol list>" to stdout for the pipeline driver; a human message to stderr.
"""
import json
import os
import sys

BUDGET = 10000
S_MAX, P_MAX, P_MIN, S_FLOOR = 50, 5, 3, 10
# Protocol priority when P < 5: the first three cover the three DISTINCT thermal
# schedules (S1=F 500K, S2=H04 1000K, S3=H10 150K-final); then the highest-yield
# replica seeds (H03, H07) by the foundation top-100 (H03 38 > H07 9).
PROTO_PRIORITY = ["F", "H04", "H10", "H03", "H07"]


def decide(n_cells, budget=BUDGET):
    N = n_cells
    if N * S_MAX * P_MAX <= budget:
        return S_MAX, P_MAX, "defaults fit the budget (no reduction)"
    # 1. cut sidechains, keep all protocols
    S = budget // (N * P_MAX)
    if S >= S_FLOOR:
        return S, P_MAX, f"cut sidechains 50->{S}, kept {P_MAX} protocols"
    # 2. sidechains at floor, cut protocols toward the floor
    S = S_FLOOR
    P = budget // (N * S_FLOOR)
    if P >= P_MIN:
        P = min(P, P_MAX)
        return S, P, f"sidechains at floor {S_FLOOR}, cut protocols 5->{P}"
    # 3. protocols at floor, cut sidechains below the floor (last resort)
    P = P_MIN
    S = max(1, budget // (N * P_MIN))
    return S, P, f"protocols at floor {P_MIN}, cut sidechains to {S} (very large K)"


def main():
    WD = os.path.realpath(sys.argv[1])
    st = json.load(open(os.path.join(WD, "02_backbone", "STATUS.json")))
    N = st["cell_count"]
    S, P, why = decide(N)
    protocols = PROTO_PRIORITY[:P]
    total = N * S * P
    out = {"n_cells": N, "sidechain_seeds": S, "n_protocols": P,
           "protocols": protocols, "total_jobs": total, "budget": BUDGET, "reason": why}
    with open(os.path.join(WD, "02_backbone", "autoscale.json"), "w") as fh:
        json.dump(out, fh, indent=2)
    sys.stderr.write(f"  auto-scale: {N} cells x {S} sidechains x {P} protocols "
                     f"= {total} jobs (budget {BUDGET}) — {why}\n")
    print(f"{S}\t{' '.join(protocols)}")


if __name__ == "__main__":
    main()
