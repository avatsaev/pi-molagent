#!/usr/bin/env python3
"""02_run_method_A.py — drive Method A (random walk) on universal cell list.

Wraps the vendored generator `lib/sidechain_gen_random.py` (self-contained; its deps
_stdlib_helpers / data_io / verify / backbone_gen are all in lib/) by:
  1. injecting universal constants from <workdir>/03_sidechain/sidechain_roles.json
  2. overriding build_cell_with_sidechains to call NEW step02 builders
  3. calling A.run_pilot(n_conf)

Args:
  <workdir>           required
  --n-conf N          conformers per cell per method (default 50)
"""
import argparse
import importlib.util
import json
import os
import sys

# ---------- args ----------
ap = argparse.ArgumentParser()
ap.add_argument("workdir")
ap.add_argument("--n-conf", type=int, default=50)
args = ap.parse_args()
WORKDIR = os.path.realpath(args.workdir)
N_CONF = args.n_conf

# ---------- in-skill paths (Method A generator is vendored into lib/) ----------
LIB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib")
STEP02_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "..", "step02_backbone", "02_backbone_gen.py")

# ---------- step02 module import (needs sys.argv pre-set) ----------
saved_argv = sys.argv[:]
sys.argv = ["02_backbone_gen.py", WORKDIR]
spec = importlib.util.spec_from_file_location("step02_bg", os.path.abspath(STEP02_SCRIPT))
step02_bg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(step02_bg)
sys.argv = saved_argv

# ---------- Method A generator (vendored: sidechain_gen_random + its deps
# _stdlib_helpers / data_io / verify / backbone_gen, all in lib/) ----------
sys.path.insert(0, LIB)
import sidechain_gen_random as A

# ---------- inject universal roles ----------
ROLES_SC = json.load(open(os.path.join(WORKDIR, "03_sidechain", "sidechain_roles.json")))
ROLES_BB = json.load(open(os.path.join(WORKDIR, "02_backbone", "backbone_roles.json")))

A.SIDECHAINS = ROLES_SC["sidechains"]   # list of {junction, arms:[{heavy_old, parent_old}]}
A.N_ATOMS_PER_CHAIN = ROLES_SC["n_atoms_per_chain"]

# UNIVERSALITY: the generator's Z-centering uses bg.BACKBONE_HEAVY/BACKBONE_H, which are
# hardcoded pro_e_oeg defaults in the vendored backbone_gen. Override them with the
# per-polymer DERIVED backbone atoms so the generator is not pro_e_oeg-specific.
A.bg.BACKBONE_HEAVY = set(ROLES_BB["backbone_heavy_atoms"])
A.bg.BACKBONE_H = set(ROLES_BB["backbone_h_atoms"])

# PILOT_CELLS in new format: rotamer tuples replace d1/d2 floats
# (the old build_cell_with_sidechains is being overridden — see below — so
# the per-cell unpacking happens in our override, not in old A code)
def cell_cfg_from_role(c):
    n_atoms_pc = ROLES_SC["n_atoms_per_chain"]
    expected = n_atoms_pc if c["n_mer"] == 1 else 2 * n_atoms_pc
    rot1 = tuple(c["rot1"])
    rot2 = tuple(c["rot2"]) if c["rot2"] is not None else None
    return (c["label"], c["n_mer"], rot1, rot2, c["flip2"], c["off"], expected)

A.PILOT_CELLS = [cell_cfg_from_role(c) for c in ROLES_SC["cells"]]

# Override build_cell_with_sidechains via shared lib (DRY)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib"))
from cell_builder_override import make_build_cell_with_sidechains
A.build_cell_with_sidechains = make_build_cell_with_sidechains(
    step02_bg,
    ROLES_BB["backbone_heavy_atoms"],
    ROLES_BB["backbone_h_atoms"],
)

# ---------- output paths ----------
OUT_DIR = os.path.join(WORKDIR, "03_sidechain", "method_A")
os.makedirs(OUT_DIR, exist_ok=True)
A._HERE = OUT_DIR

# ---------- run ----------
print(f"[step03/A] {ROLES_SC['polymer_name']} K={ROLES_SC['K']}  cells={len(A.PILOT_CELLS)}  n_conf={N_CONF}")
A.run_pilot(n_conf=N_CONF)

# ---------- minimal STATUS.json ----------
status = {"status": "PASS", "method": "A", "n_cells": len(A.PILOT_CELLS), "n_conf_per_cell": N_CONF}
with open(os.path.join(OUT_DIR, "STATUS.json"), "w") as fh:
    json.dump(status, fh, indent=2)
print(f"[step03/A] done — see {OUT_DIR}/")
