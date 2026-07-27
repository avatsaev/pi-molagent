#!/usr/bin/env python3
"""01_simulate.py — GIWAXS for one CONTCAR using the VALIDATED reference method.

Drives the user's canonical simulate_giwaxs.py (vendored verbatim here as
giwaxs_reference.py): polycrystalline fiber-texture simulation, viridis +
PowerNorm(gamma=0.25) plotting. The SCORED pattern is the ORIENTATION MIX
(default 35% edge-on + 65% face-on) — the same quantity the validated pro_e_oeg
method compared to experiment.

- The mix FRACTION is a film-specific, tunable choice: --edge-frac (default 0.35);
  it is printed on every run so the choice is never silent.
- The mosaic widths (edge 12 deg, face 15 deg) are physics from the reference and
  are fixed.
- CONTCAR -> CIF via pymatgen CifWriter(symprec=None) = P1, exactly as the reference.

(History: an earlier version drove a DEPRECATED variant [giwaxs_final_template.py:
edge-on only, cividis+LogNorm] which produced washed-out single-orientation patterns
that did NOT match the validated reference. See full_e2e/REPORT.md "bug #8/#9".)

Imports pymatgen + pygidsim (heavy) -> SLURM only (RULE #0).

Usage:
  python3 01_simulate.py --contcar <path> --out-dir <dir> [--edge-frac 0.35]
"""
import argparse
import importlib.util
import os
import sys
import numpy as np

ap = argparse.ArgumentParser()
ap.add_argument("--contcar", required=True)
ap.add_argument("--out-dir", required=True)
ap.add_argument("--edge-frac", type=float, default=0.35,
                help="edge-on fraction of the orientation mix (face-on = 1 - this). "
                     "Default 0.35 = validated pro_e_oeg film. Printed every run.")
args = ap.parse_args()
edge_frac = args.edge_frac
if not 0.0 <= edge_frac <= 1.0:
    sys.exit(f"--edge-frac must be in [0,1], got {edge_frac}")
face_frac = 1.0 - edge_frac

from pymatgen.core import Structure
from pymatgen.io.cif import CifWriter

HERE = os.path.dirname(os.path.abspath(__file__))
# Vendored VERBATIM copy of the validated pro_e_oeg scripts/giwaxs/simulate_giwaxs.py.
# We import its functions (simulate / plot); we never call its main().
spec = importlib.util.spec_from_file_location(
    "giwaxs_reference", os.path.join(HERE, "giwaxs_reference.py"))
gw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gw)

os.makedirs(args.out_dir, exist_ok=True)
cif = os.path.join(args.out_dir, "structure.cif")
CifWriter(Structure.from_file(args.contcar), symprec=None).write_file(cif)

print(f"  orientation mix: {100*edge_frac:.0f}% edge-on (W=12deg) + "
      f"{100*face_frac:.0f}% face-on (W=15deg)")

EDGE = np.array([0., 1., 0.])   # edge-on
FACE = np.array([0., 0., 1.])   # face-on
qxy, qz, img_edge = gw.simulate(cif, EDGE, 12.0)
_,   _,  img_face = gw.simulate(cif, FACE, 15.0)
img_mixed = edge_frac * img_edge + face_frac * img_face

# The SCORED pattern is the mix (matches the validated reference vs-experiment comparison).
np.save(os.path.join(args.out_dir, "pattern.npy"), img_mixed)
np.save(os.path.join(args.out_dir, "qxy.npy"), qxy)
np.save(os.path.join(args.out_dir, "qz.npy"), qz)
np.save(os.path.join(args.out_dir, "pattern_edge.npy"), img_edge)   # kept for inspection
np.save(os.path.join(args.out_dir, "pattern_face.npy"), img_face)

# 3-panel PNG (edge / face / mixed) with the reference's viridis + PowerNorm look.
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
name = os.path.basename(os.path.dirname(cif)) or os.path.basename(args.contcar)
fig, axes = plt.subplots(1, 3, figsize=(16, 5))
gw.plot(axes[0], qxy, qz, img_edge, "Edge-on")
gw.plot(axes[1], qxy, qz, img_face, "Face-on")
gw.plot(axes[2], qxy, qz, img_mixed,
        f"Mixed {100*edge_frac:.0f}/{100*face_frac:.0f}")
fig.suptitle(name, fontsize=13)
plt.tight_layout()
plt.savefig(os.path.join(args.out_dir, "pattern.png"), dpi=150, bbox_inches="tight")
plt.close()
print(f"  wrote {args.out_dir}/{{pattern.npy (mixed), pattern.png (3-panel)}}")
