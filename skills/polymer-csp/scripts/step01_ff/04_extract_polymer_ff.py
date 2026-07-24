#!/usr/bin/env python3
"""
04_extract_polymer_ff.py — extract polymer-environment FF from dimer.

For each monomer atom (excluding head/tail terminators), find its "middle twin"
in the dimer: the copy whose neighborhood is farthest (in bond-graph distance)
from any terminator H. Use that twin's atom type and CM1A-LBCC charge.

Inputs:
  <workdir>/input/{polymer.mol2, config.json}
  <workdir>/01_ff_generation/dimer/dimer.mol2
  <workdir>/01_ff_generation/opls_dimer/{final.lmp, final.mol2, final.FF.txt}

Outputs (<workdir>/01_ff_generation/polymer_ff/):
  monomer_atom_assignments.json  — per-monomer-atom: twin idx, type, charge, source
  polymer_FF.txt                 — filtered FF (types/bonds/angles/dih/imp used)
  polymer_charges.json           — final per-atom charge after symmetrization
  STATUS.json                    — PASS/FAIL + total_charge + counts

Login-node safe: pure stdlib.
"""
import json
import os
import sys
from collections import defaultdict, deque

if len(sys.argv) < 2:
    print("Usage: 04_extract_polymer_ff.py <workdir>", file=sys.stderr)
    sys.exit(1)

WORKDIR = os.path.realpath(sys.argv[1])
OUT_DIR = os.path.join(WORKDIR, "01_ff_generation", "polymer_ff")
os.makedirs(OUT_DIR, exist_ok=True)

CONFIG = json.load(open(os.path.join(WORKDIR, "input", "config.json")))
HEAD = int(CONFIG["head_atom_id"])
TAIL = int(CONFIG["tail_atom_id"])

MONO_MOL2 = os.path.join(WORKDIR, "input", "polymer.mol2")
DIMER_MOL2 = os.path.join(WORKDIR, "01_ff_generation", "dimer", "dimer.mol2")
FINAL_LMP = os.path.join(WORKDIR, "01_ff_generation", "opls_dimer", "final.lmp")
FINAL_MOL2 = os.path.join(WORKDIR, "01_ff_generation", "opls_dimer", "final.mol2")
FINAL_FF = os.path.join(WORKDIR, "01_ff_generation", "opls_dimer", "final.FF.txt")

CHARGE_TOL = 0.01  # |total charge| must be <= this after symmetrization


# -----------------------------------------------------------
# Parsers
# -----------------------------------------------------------
def parse_mol2_atoms(path):
    """Return list of (id, name, x, y, z, sybyl, resname) — 1-indexed id."""
    atoms, in_atoms = [], False
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            if s.startswith("@<TRIPOS>ATOM"):
                in_atoms = True
                continue
            if s.startswith("@<TRIPOS>"):
                in_atoms = False
                continue
            if in_atoms and s:
                p = s.split()
                atoms.append({
                    "id": int(p[0]), "name": p[1],
                    "x": float(p[2]), "y": float(p[3]), "z": float(p[4]),
                    "sybyl": p[5],
                    "resname": p[7] if len(p) > 7 else "",
                })
    return atoms


def parse_lmp(path):
    """Return (atoms, bonds, n_atom_types, type_name_by_id).

    Atoms: list of dicts with id, type_id, charge, x,y,z, type_name (from comment).
    Bonds: list of (i, j) atom-id pairs.
    """
    atoms = []
    bonds = []
    type_name_by_id = {}
    n_atom_types = None
    section = None
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            if s.endswith("atom types"):
                n_atom_types = int(s.split()[0])
                continue
            if s == "Masses":
                section = "masses"; continue
            if s.startswith("Atoms"):
                section = "atoms"; continue
            if s == "Bonds":
                section = "bonds"; continue
            if s in ("Pair Coeffs", "Bond Coeffs", "Angle Coeffs",
                     "Dihedral Coeffs", "Improper Coeffs", "Angles",
                     "Dihedrals", "Impropers", "Velocities"):
                section = "skip"; continue
            if section == "masses":
                parts = s.split("#")
                head = parts[0].split()
                tid = int(head[0])
                tname = parts[1].strip().split()[0] if len(parts) > 1 else f"T{tid}"
                type_name_by_id[tid] = tname
            elif section == "atoms":
                parts = s.split("#")
                p = parts[0].split()
                # id molID type q x y z
                atoms.append({
                    "id": int(p[0]),
                    "type_id": int(p[2]),
                    "charge": float(p[3]),
                    "x": float(p[4]), "y": float(p[5]), "z": float(p[6]),
                })
            elif section == "bonds":
                p = s.split()
                bonds.append((int(p[2]), int(p[3])))
    for a in atoms:
        a["type_name"] = type_name_by_id[a["type_id"]]
    return atoms, bonds, n_atom_types, type_name_by_id


# -----------------------------------------------------------
# Twin mapping (deterministic from polymer-builder convention)
# -----------------------------------------------------------
# polymer-builder writes M001 (1..N_mono - 1, dropping TAIL) then M002 (1..N_mono - 1, dropping HEAD).
# For pro_e_oeg: HEAD=86, TAIL=87, N_mono=87. M001=1..86 (drop tail=87). M002=87..172 (drop head=86).
def make_twin_funcs(n_mono, head, tail):
    n_copy = n_mono - 1  # one terminator removed per copy

    def m001(a):
        if a == tail:
            return None
        return a if a < tail else a - 1

    def m002(a):
        if a == head:
            return None
        local = a if a < head else a - 1  # 1..(n_mono-1)
        return n_copy + local

    return m001, m002, n_copy


def graph_dist(bonds_adj, src, targets):
    """BFS distance from src atom to ANY of targets. Returns min."""
    if src in targets:
        return 0
    visited = {src}
    q = deque([(src, 0)])
    while q:
        node, d = q.popleft()
        for nb in bonds_adj[node]:
            if nb in targets:
                return d + 1
            if nb not in visited:
                visited.add(nb)
                q.append((nb, d + 1))
    return 10**9  # unreachable


# -----------------------------------------------------------
# Main
# -----------------------------------------------------------
monomer_atoms = parse_mol2_atoms(MONO_MOL2)
dimer_atoms = parse_mol2_atoms(DIMER_MOL2)
final_lmp_atoms, dimer_bonds, n_types, type_name_by_id = parse_lmp(FINAL_LMP)
final_mol2_atoms = parse_mol2_atoms(FINAL_MOL2)

N_MONO = len(monomer_atoms)
N_DIM = len(dimer_atoms)
N_COPY_EXPECTED = N_MONO - 1

assert N_DIM == 2 * (N_MONO - 1), f"dimer size {N_DIM} != 2*(monomer-1) {2*(N_MONO-1)}"
assert len(final_lmp_atoms) == N_DIM
assert len(final_mol2_atoms) == N_DIM

# Coordinate sanity check: final.lmp atoms must align with dimer.mol2 atoms
for a, d in zip(final_lmp_atoms, dimer_atoms):
    for k in ("x", "y", "z"):
        assert abs(a[k] - d[k]) < 1e-3, f"coord mismatch at atom {a['id']}"

# Build bond adjacency from dimer bonds (final.lmp)
adj = defaultdict(set)
for i, j in dimer_bonds:
    adj[i].add(j); adj[j].add(i)

# Identify terminator atoms in dimer
m001_func, m002_func, n_copy = make_twin_funcs(N_MONO, HEAD, TAIL)
# Terminators that remain in the dimer:
#   M001 HEAD (still present): dimer idx = m001_func(HEAD)
#   M002 TAIL (still present): dimer idx = m002_func(TAIL)
TERM_M001_HEAD = m001_func(HEAD)
TERM_M002_TAIL = m002_func(TAIL)
terminator_set = {TERM_M001_HEAD, TERM_M002_TAIL}
print(f"  dimer terminators (still present): M001 head={TERM_M001_HEAD}, M002 tail={TERM_M002_TAIL}")

# For each monomer atom, pick best twin
assignments = {}
charge_log = []
for a in range(1, N_MONO + 1):
    if a == HEAD or a == TAIL:
        # Terminator H — not part of polymer
        continue
    t1 = m001_func(a)
    t2 = m002_func(a)
    candidates = []
    for t, src in [(t1, "M001"), (t2, "M002")]:
        if t is None:
            continue
        d_term = graph_dist(adj, t, terminator_set)
        candidates.append((d_term, src, t))
    # Pick twin with greatest distance to any terminator
    candidates.sort(reverse=True)
    best_d, best_src, best_t = candidates[0]
    chosen_atom = final_lmp_atoms[best_t - 1]
    chosen_q = chosen_atom["charge"]
    chosen_type_id = chosen_atom["type_id"]
    chosen_type_name = chosen_atom["type_name"]

    # If multiple twins equally deep — average their charges
    deep = [c for c in candidates if c[0] == best_d]
    if len(deep) > 1:
        qs = [final_lmp_atoms[c[2] - 1]["charge"] for c in deep]
        chosen_q = sum(qs) / len(qs)
        charge_log.append(
            f"monomer {a}: avg charge over twins {[c[2] for c in deep]} "
            f"= {chosen_q:+.6f} (raw {qs})"
        )

    assignments[a] = {
        "dimer_twin_id": best_t,
        "source_copy": best_src,
        "terminator_dist": best_d,
        "type_id": chosen_type_id,
        "type_name": chosen_type_name,
        "charge": chosen_q,
    }

# Charge symmetrization: residual spread across all assigned atoms
total = sum(v["charge"] for v in assignments.values())
n_assigned = len(assignments)
residual = -total / n_assigned
charge_log.append(f"\ntotal before symmetrize: {total:+.6f} e")
charge_log.append(f"distributing residual {residual:+.6f} e across {n_assigned} atoms")
for a in assignments:
    assignments[a]["charge"] += residual
    assignments[a]["charge"] = round(assignments[a]["charge"], 6)
total_after = sum(v["charge"] for v in assignments.values())
charge_log.append(f"total after symmetrize:  {total_after:+.6f} e")

# -----------------------------------------------------------
# Filter polymer_FF.txt to only types/interactions used
# -----------------------------------------------------------
used_type_names = {v["type_name"] for v in assignments.values()}

def keep_line(line, used):
    """Keep line if its `# Tname` or `# Tname-Tname...` comment uses only `used` types."""
    if "#" not in line:
        return True
    comment = line.split("#", 1)[1].strip()
    if not comment:
        return True
    # Skip header comments
    if comment.startswith(("merged", "Pair", "Bond", "Angle", "Dihedral", "Improper")):
        return True
    tokens = comment.split()[0].split("-")
    return all(t in used for t in tokens)

with open(FINAL_FF) as fh:
    ff_lines = fh.readlines()

filtered = []
section = None
for line in ff_lines:
    s = line.rstrip()
    if s.startswith("#"):
        section = s
        filtered.append(line); continue
    if s.startswith("###") or not s.strip():
        filtered.append(line); continue
    if keep_line(s, used_type_names):
        filtered.append(line)

with open(os.path.join(OUT_DIR, "polymer_FF.txt"), "w") as fh:
    fh.writelines(filtered)

# -----------------------------------------------------------
# Outputs
# -----------------------------------------------------------
with open(os.path.join(OUT_DIR, "monomer_atom_assignments.json"), "w") as fh:
    json.dump({str(k): v for k, v in assignments.items()}, fh, indent=2)

with open(os.path.join(OUT_DIR, "polymer_charges.json"), "w") as fh:
    json.dump({str(k): v["charge"] for k, v in assignments.items()}, fh, indent=2)

with open(os.path.join(OUT_DIR, "charge_symmetrize.log"), "w") as fh:
    fh.write("\n".join(charge_log) + "\n")

status = {
    "status": "PASS" if abs(total_after) < CHARGE_TOL else "FAIL",
    "n_monomer_atoms": N_MONO,
    "n_polymer_atoms": n_assigned,
    "n_excluded_terminators": 2,
    "total_charge_raw": round(total, 6),
    "total_charge_after_symmetrize": round(total_after, 6),
    "charge_residual_per_atom": round(residual, 6),
    "n_unique_types_used": len(used_type_names),
    "polymer_FF_lines": len(filtered),
}
with open(os.path.join(OUT_DIR, "STATUS.json"), "w") as fh:
    json.dump(status, fh, indent=2)

print(json.dumps(status, indent=2))
if status["status"] == "FAIL":
    sys.exit(1)
