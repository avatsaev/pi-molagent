#!/usr/bin/env python3
"""recall_gate.py — the falsifier: does the funnel ever discard a true low-energy polymorph?

Port of Test 12 (skill_test1/12_recall_gate/distinctness/check_distinct.py) with the
hardcoded fail bar (-5.932) replaced by a GENERIC, self-calibrating bar (Critic C3):

    bar = min(e_at over VASP-tight tops) - k * sigma_VASP
    sigma_VASP ~ 0.025 eV/atom, k = 1
    (NB: 0.025 is NOT a measured VASP noise floor — the measured loose<->tight VASP
     self-noise is <=0.8 meV/atom, ~30x smaller. 0.025 is the polymorph-GAP scale
     [~22-25 meV/atom neighbour spacing], used as a conservative recall margin. See
     notes/HISTORY.md.)

FAIL = any LAMMPS-REJECTED structure that, after VASP-loose relaxation, lands at
       e_at <= bar AND is structurally DISTINCT from every tight top
       (StructureMatcher.fit()==False vs all). Matching a top = basin collapse = PASS
       (the funnel would have found it via a different candidate).

Locked matcher (validated functional, Test 12):
  StructureMatcher(ltol=0.2, stol=0.3, angle_tol=5, primitive_cell=True)

Inputs (under <workdir>):
  09_recall_gate/vasp_loose/*/{CONTCAR,OUTCAR}   adversarial rejects, VASP-loose relaxed
  07_vasp/tight/*/{CONTCAR,OUTCAR}               the tight tops (reference band)
Output:
  09_recall_gate/recall_results.json + recall_table.md + printed VERDICT

Imports pymatgen -> run on SLURM via run_recall.sh (RULE #0).

Honest limit: sampling-based. PASS = "no missed winner in an adversarial sample",
not a completeness proof.
"""
import argparse
import glob
import json
import os

from pymatgen.core import Structure
from pymatgen.analysis.structure_matcher import StructureMatcher

SIGMA_VASP = 0.025   # eV/atom — polymorph-gap safety margin (NOT measured noise; see docstring)
K = 1.0

sm = StructureMatcher(ltol=0.2, stol=0.3, angle_tol=5, primitive_cell=True)


def e_per_atom(outcar):
    """Final 'energy without entropy' / NIONS (pure parse, as in Test 12)."""
    nions = e = None
    with open(outcar, errors="replace") as fh:
        for line in fh:
            if "NIONS" in line and nions is None:
                nions = int(line.split()[-1])
            if "energy  without entropy" in line:
                e = float(line.split()[-1])
    return e / nions if (e is not None and nions) else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    args = ap.parse_args()
    wd = os.path.realpath(args.workdir)
    here = os.path.join(wd, "09_recall_gate")
    top_dir = os.path.join(wd, "07_vasp", "tight")
    loose_dir = os.path.join(wd, "07_vasp", "loose")
    rej_dir = os.path.join(here, "vasp_loose")

    tops = {}
    top_eats = []
    for c in sorted(glob.glob(os.path.join(top_dir, "*", "CONTCAR"))):
        d = os.path.dirname(c)
        name = os.path.basename(d)
        outcar = os.path.join(d, "OUTCAR")
        # Only CONVERGED tops define the band. A truncated/failed top must not
        # silently lower the bar and weaken the falsifier (Critic HIGH #3).
        if not os.path.exists(outcar) or \
           "reached required accuracy" not in open(outcar, errors="replace").read():
            print(f"  [skip top] {name}: not converged", flush=True)
            continue
        try:
            s = Structure.from_file(c)
        except Exception as e:
            print(f"  [skip top] {name}: unreadable CONTCAR ({e})", flush=True)
            continue
        # MED-9: the rejects are relaxed at the LOOSE tier (EDIFFG=-0.03). Looser force
        # convergence leaves structures systematically higher in energy, so comparing
        # loose rejects against a TIGHT band is biased toward PASS. Build the bar from
        # the tops' LOOSE energies instead — apples to apples, same tier the screen
        # actually selected on. Geometry for matching still comes from the tight CONTCAR.
        loose_outcar = os.path.join(loose_dir, name, "OUTCAR")
        eat = e_per_atom(loose_outcar) if os.path.exists(loose_outcar) else None
        if eat is None:
            print(f"  [skip top] {name}: no LOOSE e_at ({loose_outcar})", flush=True)
            continue
        tops[name] = s
        top_eats.append(eat)
    if not top_eats:
        raise SystemExit(f"no CONVERGED tight-top e_at found under {top_dir}")

    bar = min(top_eats) - K * SIGMA_VASP
    band_max = max(top_eats)

    rows = []
    for c in sorted(glob.glob(os.path.join(rej_dir, "*", "CONTCAR"))):
        d = os.path.dirname(c)
        name = os.path.basename(d)
        try:
            s = Structure.from_file(c)
        except Exception as e:
            print(f"  [skip reject] {name}: unreadable CONTCAR ({e})", flush=True)
            continue
        eat = e_per_atom(os.path.join(d, "OUTCAR"))
        matches, best_rms = [], None
        for tname, tstruct in tops.items():
            if s.composition.reduced_formula != tstruct.composition.reduced_formula:
                continue
            try:
                if sm.fit(s, tstruct):
                    matches.append(tname)
            except Exception:
                pass
            rms = sm.get_rms_dist(s, tstruct)
            if rms is not None and (best_rms is None or rms[0] < best_rms[0]):
                best_rms = (rms[0], tname)
        distinct = len(matches) == 0
        breach = (eat is not None and eat <= bar)
        rows.append({
            "reject": name, "e_at": eat,
            "in_top_band": (eat is not None and eat <= band_max),
            "below_fail_bar": breach, "distinct": distinct,
            "n_matches": len(matches), "matches": matches,
            "best_rms": None if best_rms is None else round(best_rms[0], 4),
            "best_match": None if best_rms is None else best_rms[1],
            "recall_FAIL": bool(breach and distinct),
        })

    rows.sort(key=lambda r: (r["e_at"] if r["e_at"] is not None else 0.0))
    any_fail = any(r["recall_FAIL"] for r in rows)

    # MED-8: the falsifier is only as strong as the rejects that actually relaxed. If a
    # picked reject's VASP job died it leaves no CONTCAR and silently drops out — the
    # gate could "PASS" because the falsification attempts never ran. Cross-check the
    # processed rejects against the picked set and record any that went missing (esp.
    # the garbage_control, the one most likely to fail to relax).
    picked_csv = os.path.join(here, "rejects.csv")
    missing = []
    if os.path.exists(picked_csv):
        import csv as _csv
        picked = {r["gid"]: r.get("pick_reason", "?")
                  for r in _csv.DictReader(open(picked_csv))}
        got = {r["reject"] for r in rows}
        missing = [{"gid": g, "pick_reason": why} for g, why in picked.items()
                   if g not in got]
        for m in missing:
            print(f"  [MISSING reject] {m['gid']} ({m['pick_reason']}) — no CONTCAR; "
                  f"its falsification attempt did NOT run", flush=True)

    os.makedirs(here, exist_ok=True)
    json.dump({"fail_bar": bar, "band_min": min(top_eats), "band_max": band_max,
               "sigma_VASP": SIGMA_VASP, "k": K, "n_top_ref": len(tops),
               "n_rejects_run": len(rows), "n_rejects_missing": len(missing),
               "missing_rejects": missing,
               "verdict": "FAIL" if any_fail else "PASS", "rows": rows},
              open(os.path.join(here, "recall_results.json"), "w"), indent=2)

    with open(os.path.join(here, "recall_table.md"), "w") as f:
        f.write("# Recall gate — StructureMatcher(ltol=0.2, stol=0.3, angle_tol=5)\n\n")
        f.write(f"Top winners: {len(tops)} refs (loose-scale e/atom, same tier as the "
                f"rejects), band min={min(top_eats):.4f} max={band_max:.4f} eV/atom. "
                f"Bar = min - {K}*{SIGMA_VASP} = {bar:.4f} eV/atom AND distinct.\n\n")
        f.write("| reject | e/atom | <=bar | distinct | matches | best_rms(match) | RECALL FAIL |\n")
        f.write("|---|---:|:--:|:--:|---:|---|:--:|\n")
        for r in rows:
            e = f"{r['e_at']:.4f}" if r["e_at"] is not None else "-"
            f.write(f"| {r['reject']} | {e} | "
                    f"{'Y' if r['below_fail_bar'] else '-'} | "
                    f"{'Y' if r['distinct'] else '-'} | {r['n_matches']} | "
                    f"{r['best_rms']} ({r['best_match']}) | "
                    f"{'*** YES ***' if r['recall_FAIL'] else '-'} |\n")
        f.write(f"\n**VERDICT: {'RECALL FAIL' if any_fail else 'PASS'}** — "
                f"{'a reject is below the bar AND distinct: STOP, fix generator or widen top-N.' if any_fail else 'no reject is both below the bar and distinct.'}\n")

    print(f"fail_bar = {bar:.4f} eV/atom (band min {min(top_eats):.4f} - {K}*{SIGMA_VASP})")
    print("VERDICT:", "RECALL FAIL" if any_fail else "PASS")
    for r in rows:
        e = f"{r['e_at']:.4f}" if r["e_at"] is not None else "None"
        print(f"  {r['reject']:<40s} e={e}  distinct={r['distinct']}  "
              f"matches={r['n_matches']}  FAIL={r['recall_FAIL']}")


if __name__ == "__main__":
    main()
