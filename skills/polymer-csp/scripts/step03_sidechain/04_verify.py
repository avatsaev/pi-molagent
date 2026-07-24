#!/usr/bin/env python3
"""04_verify.py — aggregate Method A output into REPORT + STATUS.

Reads:
  <workdir>/03_sidechain/method_A/summary_index.csv
Writes:
  <workdir>/03_sidechain/{STATUS.json, REPORT.md}
"""
import csv
import json
import os
import sys

if len(sys.argv) < 2:
    print("Usage: 04_verify.py <workdir>", file=sys.stderr); sys.exit(1)
WORKDIR = os.path.realpath(sys.argv[1])
SC_DIR = os.path.join(WORKDIR, "03_sidechain")

ROLES = json.load(open(os.path.join(SC_DIR, "sidechain_roles.json")))


def summarize(method):
    csv_path = os.path.join(SC_DIR, f"method_{method}", "summary_index.csv")
    if not os.path.exists(csv_path):
        return None
    rows = list(csv.DictReader(open(csv_path)))
    n_total = len(rows)
    n_hard = sum(1 for r in rows if r["hard_pass"] in ("True", "true", "1"))
    n_quality = sum(1 for r in rows if r["quality_pass"] in ("True", "true", "1"))
    cells_seen = set(r["cell"] for r in rows)
    return {
        "method": method, "n_total": n_total,
        "n_hard": n_hard, "n_quality": n_quality,
        "hard_rate": round(n_hard / max(n_total, 1), 4),
        "quality_rate": round(n_quality / max(n_total, 1), 4),
        "n_cells": len(cells_seen),
    }


sumA = summarize("A")

n_cells_expected = len(ROLES["cells"])
overall = sumA is not None and sumA["n_cells"] == n_cells_expected and sumA["hard_rate"] >= 0.50

status = {
    "status": "PASS" if overall else "FAIL",
    "polymer": ROLES["polymer_name"],
    "K": ROLES["K"],
    "n_cells_expected": n_cells_expected,
    "method_A": sumA,
    "criteria": "n_cells matches sidechain_roles AND hard_rate >= 0.50",
}
with open(os.path.join(SC_DIR, "STATUS.json"), "w") as fh:
    json.dump(status, fh, indent=2)

md = [f"# Step 03 Sidechain Population — {ROLES['polymer_name']} K={ROLES['K']}\n",
      f"**Overall:** {'PASS' if overall else 'FAIL'}\n",
      f"Cells: {n_cells_expected}\n"]
for m_name, s in [("A", sumA)]:
    if s is None:
        md.append(f"- Method {m_name}: NOT RUN")
        continue
    md.append(f"- **Method {s['method']}**: {s['n_total']} conformers — "
              f"hard {s['n_hard']}/{s['n_total']} ({100*s['hard_rate']:.1f}%), "
              f"quality {s['n_quality']}/{s['n_total']} ({100*s['quality_rate']:.1f}%), "
              f"{s['n_cells']}/{n_cells_expected} cells covered")
with open(os.path.join(SC_DIR, "REPORT.md"), "w") as fh:
    fh.write("\n".join(md) + "\n")

print(json.dumps(status, indent=2))
if not overall: sys.exit(1)
