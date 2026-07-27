#!/usr/bin/env python3
"""03_report.py — final REPORT.md from scoring.csv."""
import argparse
import csv
import json
import os

ap = argparse.ArgumentParser()
ap.add_argument("--workdir", required=True)
args = ap.parse_args()

GW = os.path.join(os.path.realpath(args.workdir), "08_giwaxs")
rows = list(csv.DictReader(open(os.path.join(GW, "scoring.csv"))))

if not rows:
    print("no scoring rows", file=__import__("sys").stderr); raise SystemExit(1)

lines = ["# step08_giwaxs report\n"]
lines.append(f"**Total candidates scored:** {len(rows)}\n")

lines.append("## Top 3 by L2 distance (lowest = best)\n")
lines.append("| rank | name | L2 | cosine |")
lines.append("|---|---|---|---|")
for r in rows[:3]:
    lines.append(f"| {r['rank']} | {r['name']} | {r['l2']} | {r['cosine']} |")

winner = rows[0]
gap_to_2nd = float(rows[1]["l2"]) - float(winner["l2"]) if len(rows) > 1 else 0
lines.append(f"\n## Winner\n")
lines.append(f"**{winner['name']}** — L2 = {winner['l2']}, cosine = {winner['cosine']}")
if len(rows) > 1:
    lines.append(f"Gap to #2: {gap_to_2nd:.4f} L2 units.")
    if gap_to_2nd > 0.01:
        lines.append("**Confidence: HIGH** (clear margin over #2)")
    else:
        lines.append("**Confidence: LOW** (tight margin — consider both)")

lines.append(f"\n## Files\n")
lines.append(f"- `scoring.csv` — ranked similarity")
lines.append(f"- `per_struct/<name>/pattern.{{png,npy}}` — simulated patterns")

with open(os.path.join(GW, "REPORT.md"), "w") as fh:
    fh.write("\n".join(lines) + "\n")

with open(os.path.join(GW, "STATUS.json"), "w") as fh:
    json.dump({"status": "DONE", "winner": winner["name"], "n": len(rows)}, fh, indent=2)

print(f"  wrote {GW}/REPORT.md")
