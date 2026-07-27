#!/usr/bin/env python3
"""02_score.py — score every simulated pattern against the experimental reference.

Args:
  --workdir   contains 08_giwaxs/per_struct/<NN>/pattern.npy
  --exp-image path to experimental GIWAXS PNG
  --grid-shape H,W (default 275,500)

Output:
  <workdir>/08_giwaxs/scoring.csv
"""
import argparse
import csv
import glob
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "lib"))
from giwaxs_utils import load_image_as_pattern, log_normalize, score_l2, score_cosine

ap = argparse.ArgumentParser()
ap.add_argument("--workdir", required=True)
ap.add_argument("--exp-image", required=True)
ap.add_argument("--grid-shape", default="275,500")
args = ap.parse_args()

WORKDIR = os.path.realpath(args.workdir)
GW_DIR = os.path.join(WORKDIR, "08_giwaxs")
PER_STRUCT = os.path.join(GW_DIR, "per_struct")
out_csv = os.path.join(GW_DIR, "scoring.csv")

grid_shape = tuple(int(x) for x in args.grid_shape.split(","))

import numpy as np
exp_pattern = load_image_as_pattern(args.exp_image, grid_shape=grid_shape)
exp_log = log_normalize(exp_pattern)

rows = []
for sdir in sorted(glob.glob(f"{PER_STRUCT}/*/")):
    name = os.path.basename(os.path.normpath(sdir))
    pat_path = os.path.join(sdir, "pattern.npy")
    if not os.path.exists(pat_path): continue
    sim = np.load(pat_path)
    # Resize sim to grid_shape if needed
    if sim.shape != grid_shape:
        from PIL import Image
        sim = np.array(Image.fromarray(sim.astype(float))
                       .resize((grid_shape[1], grid_shape[0]), Image.BILINEAR))
    sim_log = log_normalize(sim)
    l2 = score_l2(sim_log, exp_log)
    cos = score_cosine(sim_log, exp_log)
    rows.append({"name": name, "l2": round(l2, 5), "cosine": round(cos, 5)})

rows.sort(key=lambda r: r["l2"])
for i, r in enumerate(rows, 1):
    r["rank"] = i

with open(out_csv, "w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=["rank", "name", "l2", "cosine"])
    w.writeheader()
    for r in rows: w.writerow(r)
print(f"  scored {len(rows)} structures → {out_csv}")
print(f"  best: {rows[0]['name']} (L2={rows[0]['l2']}, cos={rows[0]['cosine']})")
