#!/usr/bin/env python3
"""05_harvest.py — parse lammps.log of completed structs into a CSV.

Extracts CRYSTAL_PREDICT_FINAL_{PE, VOL, DENSITY, LX, LY, LZ, XY, XZ, YZ}.
Output: <workdir>/04_lammps/results.csv (one row per completed struct).
"""
import argparse
import csv
import json
import os
import re
import sys

ap = argparse.ArgumentParser()
ap.add_argument("workdir")
args = ap.parse_args()
WORKDIR = os.path.realpath(args.workdir)
JOBS_BASE = os.path.join(WORKDIR, "04_lammps", "jobs")

manifest = json.load(open(os.path.join(JOBS_BASE, "manifest.json")))

KEYS = ["PE", "VOL", "DENSITY", "LX", "LY", "LZ", "XY", "XZ", "YZ"]
RE_KV = {k: re.compile(rf"CRYSTAL_PREDICT_FINAL_{k}\s*=\s*([-\d.eE+]+)") for k in KEYS}

rows = []
for j in manifest:
    for d in sorted(os.listdir(j["job_dir"])):
        if not d.startswith("struct_"): continue
        log = os.path.join(j["job_dir"], d, "lammps.log")
        if not os.path.exists(log): continue
        with open(log) as fh: content = fh.read()
        if "CRYSTAL_PREDICT_FINAL_PE" not in content: continue
        row = {"protocol": j["protocol"], "method": j["method"], "cell": j["cell"], "struct": d}
        for k in KEYS:
            m = RE_KV[k].search(content)
            row[k] = float(m.group(1)) if m else None
        rows.append(row)

out_path = os.path.join(WORKDIR, "04_lammps", "results.csv")
fields = ["protocol", "method", "cell", "struct"] + KEYS
with open(out_path, "w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=fields)
    w.writeheader()
    for r in rows: w.writerow(r)

print(f"  harvested {len(rows)} completed structs → {out_path}")
if rows:
    # Quick stats per (protocol, method)
    from collections import defaultdict
    groups = defaultdict(list)
    for r in rows:
        groups[(r["protocol"], r["method"])].append(r)
    print(f"\n{'protocol':<6}{'meth':<5}{'count':<7}{'min PE':<14}{'min DENSITY':<14}{'mean Lz':<10}")
    for (p, m), rs in sorted(groups.items()):
        pes = [r["PE"] for r in rs if r["PE"] is not None]
        dens = [r["DENSITY"] for r in rs if r["DENSITY"] is not None]
        lzs = [r["LZ"] for r in rs if r["LZ"] is not None]
        print(f"{p:<6}{m:<5}{len(rs):<7}{min(pes) if pes else '-':<14.2f}"
              f"{max(dens) if dens else '-':<14.4f}{(sum(lzs)/len(lzs)) if lzs else 0:<10.3f}")
