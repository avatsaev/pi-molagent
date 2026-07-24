#!/usr/bin/env python3
"""overview.py — assemble OVERVIEW.md, the full funnel accounting for a run.

Reads whatever stage outputs exist under <workdir> and writes <workdir>/OVERVIEW.md.
Safe to call at any point — stages not yet run show as "not run". Pure stdlib.
"""
import csv
import json
import os
import sys

WD = os.path.realpath(sys.argv[1])


def p(*a):
    return os.path.join(WD, *a)


def jload(path):
    try:
        return json.load(open(path))
    except Exception:
        return None


def nrows(path):
    try:
        with open(path) as fh:
            return max(0, sum(1 for _ in fh) - 1)   # minus header
    except Exception:
        return None


L = []
bb = jload(p("02_backbone", "STATUS.json")) or {}
roles = jload(p("02_backbone", "backbone_roles.json")) or {}
cfg = jload(p("input", "config.json")) or {}
polymer = roles.get("polymer_name") or cfg.get("polymer_name", "?")
K = bb.get("K", roles.get("K", "?"))

L.append(f"# polymer-csp run overview — {polymer}\n")
L.append(f"- **K** (backbone ring systems): {K}")
L.append(f"- Head / Tail atoms: {cfg.get('head_atom_id', '?')} / {cfg.get('tail_atom_id', '?')}\n")

# ---- backbone (count cells from summary.csv; robust to which STATUS.json is present) ----
def count_cells():
    mono = dim = 0
    try:
        with open(p("02_backbone", "summary.csv")) as fh:
            next(fh)
            for line in fh:
                lbl = line.split(",")[0]
                if lbl.startswith("M_"):
                    mono += 1
                elif lbl.startswith("D_"):
                    dim += 1
        return mono, dim
    except Exception:
        return None, None


L.append("## Backbone cells (step 02)")
mono, dim = count_cells()
if mono is not None:
    L.append(f"- monomer cells: {mono} · dimer cells: {dim}")
    if isinstance(K, int):
        enum_dim = 2 ** (2 * K)   # (2^(K-1))^2 rotamer pairs x flip x slip
        L.append(f"- dimer combinations enumerated: {enum_dim}; skipped (different-length "
                 f"chains — impossible in one periodic cell): {enum_dim - dim}")
    L.append(f"- **valid cells: {mono + dim}**\n")
elif bb:
    L.append(f"- **valid cells: {bb.get('cell_count', '?')}**\n")
else:
    L.append("- not run\n")

# ---- auto-scale ----
asc = jload(p("02_backbone", "autoscale.json"))
L.append("## Budget scaling (steps 03–04)")
if asc:
    L.append(f"- **{asc['n_cells']} cells × {asc['sidechain_seeds']} sidechains × "
             f"{asc['n_protocols']} protocols = {asc['total_jobs']} jobs** (budget {asc['budget']})")
    L.append(f"- decision: {asc['reason']}")
    L.append(f"- protocols: {', '.join(asc['protocols'])}\n")
else:
    L.append("- not scaled yet\n")

# ---- funnel ----
L.append("## Funnel")
L.append("| stage | in | out |")
L.append("|---|---|---|")

sc = jload(p("03_sidechain", "STATUS.json"))
m = (sc or {}).get("method_A")
if m:
    L.append(f"| 03 sidechains (Method A) | {m.get('n_cells', '?')} cells | "
             f"{m.get('n_hard', '?')}/{m.get('n_total', '?')} hard-pass "
             f"({100 * m.get('hard_rate', 0):.1f}%) |")
else:
    L.append("| 03 sidechains | — | not run |")

lb = nrows(p("05_opls_screen", "leaderboard.csv"))
tn = nrows(p("05_opls_screen", "topN.csv"))
best_eat = None
try:
    with open(p("05_opls_screen", "leaderboard.csv")) as fh:
        rows = list(csv.DictReader(fh))
        if rows:
            best_eat = float(rows[0]["e_at"])
except Exception:
    pass
if lb is not None:
    out = f"{lb} ranked, top {tn}" + (f", best e_at {best_eat:.4f} eV/atom" if best_eat is not None else "")
else:
    out = "not run"
L.append(f"| 04 LAMMPS + OPLS rank | {lb if lb is not None else '—'} relaxed | {out} |")

dd = nrows(p("06_dedupe", "distinct.csv"))
L.append(f"| 06 dedupe | {tn if tn is not None else '—'} ranked | "
         f"{(str(dd) + ' distinct basins') if dd is not None else 'not run'} |")

vl = nrows(p("07_vasp", "loose", "results_loose.csv"))
L.append(f"| 07 VASP loose | {dd if dd is not None else '—'} basins | "
         f"{(str(vl) + ' results') if vl is not None else 'not run'} |")

vt = nrows(p("07_vasp", "tight", "results_tight.csv"))
L.append(f"| 08 VASP tight | loose top-K | "
         f"{(str(vt) + ' results') if vt is not None else 'not run'} |")

rc = jload(p("09_recall_gate", "recall_results.json"))
L.append(f"| 09 recall gate | rejects | {rc.get('verdict', 'not run') if rc else 'not run'} |")

giw = os.path.isdir(p("08_giwaxs"))
L.append(f"| 10 GIWAXS | tight structures | {'simulated' if giw else 'not run'} |")

open(p("OVERVIEW.md"), "w").write("\n".join(L) + "\n")
print(f"  wrote {p('OVERVIEW.md')}")
