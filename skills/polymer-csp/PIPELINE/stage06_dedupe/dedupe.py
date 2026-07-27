#!/usr/bin/env python3
"""dedupe.py — collapse the OPLS top-N into distinct structural basins.

So VASP is not spent relaxing duplicates. Greedy over the leaderboard (ascending
e_at): the first structure in a basin is its representative (lowest energy); any
later structure that StructureMatcher.fit()s an accepted rep is a duplicate.

Locked matcher (Test 12, validated functional):
  StructureMatcher(ltol=0.2, stol=0.3, angle_tol=5, primitive_cell=True)

Input : <workdir>/05_opls_screen/topN.csv   (gid, relaxed_data, e_at, ...)
Output: <workdir>/06_dedupe/distinct.csv    (one representative row per basin,
        same columns + basin_size), consumed by run_vasp.py --tier loose.

Imports pymatgen -> MUST run on SLURM via run_dedupe.sh (RULE #0). POSCARs are
generated through PIPELINE/lib/write_poscar.py so element typing is mass-correct;
species ORDER is irrelevant to StructureMatcher, so no POTCAR is needed here.
"""
import argparse
import csv
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import write_poscar as wp  # noqa: E402

from pymatgen.core import Structure                                   # noqa: E402
from pymatgen.analysis.structure_matcher import StructureMatcher      # noqa: E402

# same preference list as run_vasp; order does not matter for matching but a
# deterministic one keeps POSCARs reproducible.
PREFERRED_ORDER = ["C", "H", "B", "N", "O", "F", "Si", "P", "S", "Cl", "Br", "I",
                   "Na", "Mg", "Al", "K"]


def struct_from_relaxed(relaxed_data, scratch):
    box, atoms, tm = wp.parse_lmp(relaxed_data)
    present = {wp.closest_element(tm[t]) for _, t, *_ in atoms}
    order = [e for e in PREFERRED_ORDER if e in present]
    poscar = os.path.join(scratch, "POSCAR")
    wp.write_poscar(poscar, box, atoms, tm, order, title="dedupe")
    return Structure.from_file(poscar)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    args = ap.parse_args()
    wd = os.path.realpath(args.workdir)

    topn_csv = os.path.join(wd, "05_opls_screen", "topN.csv")
    if not os.path.exists(topn_csv):
        sys.exit(f"missing {topn_csv} — run 06_rank_opls.py first")
    rows = list(csv.DictReader(open(topn_csv)))
    rows.sort(key=lambda r: float(r["e_at"]))  # ascending: best is basin rep

    sm = StructureMatcher(ltol=0.2, stol=0.3, angle_tol=5, primitive_cell=True)

    reps = []          # list of {row, struct, formula, basin, members[]}
    skipped = []       # gids we could not build a Structure for
    with tempfile.TemporaryDirectory() as scratch:
        for r in rows:
            try:
                s = struct_from_relaxed(r["relaxed_data"], scratch)
            except Exception as e:
                print(f"  [skip] {r['gid']}: {e}", file=sys.stderr)
                skipped.append(r["gid"])
                continue
            formula = s.composition.reduced_formula
            matched = None
            for rep in reps:
                if rep["formula"] != formula:
                    continue
                try:
                    if sm.fit(rep["struct"], s):
                        matched = rep
                        break
                except Exception:
                    continue
            if matched is None:
                reps.append({"row": r, "struct": s, "formula": formula,
                             "basin": 1, "members": [r["gid"]]})
            else:
                matched["basin"] += 1
                matched["members"].append(r["gid"])   # this gid is a duplicate of the rep

    out_dir = os.path.join(wd, "06_dedupe")
    os.makedirs(out_dir, exist_ok=True)
    out_csv = os.path.join(out_dir, "distinct.csv")
    # carry topN columns except the stale row-position 'rank' (meaningless post-dedupe)
    in_fields = [k for k in (rows[0].keys() if rows else ["gid", "relaxed_data", "e_at"])
                 if k != "rank"]
    fields = in_fields + ["basin_size"]
    reps.sort(key=lambda rp: float(rp["row"]["e_at"]))
    with open(out_csv, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for rp in reps:
            w.writerow({**rp["row"], "basin_size": rp["basin"]})

    collapsed = len(rows) - len(reps) - len(skipped)
    pct = (100 * collapsed / len(rows)) if rows else 0
    print(f"  {len(rows)} candidates -> {len(reps)} distinct basins -> {out_csv}")
    print(f"  collapsed {collapsed} duplicates ({pct:.0f}% of top-N)"
          + (f", {len(skipped)} unbuildable/skipped" if skipped else ""))

    # Persistent, human-readable record of the dedupe decision (the skill always
    # reports this step). One row per distinct basin; duplicates listed under their rep.
    report = os.path.join(out_dir, "DEDUPE_REPORT.md")
    with open(report, "w") as f:
        f.write("# Dedupe report — collapsing look-alike packings to distinct basins\n\n")
        f.write(f"- Candidates in (top-N by OPLS e_at): **{len(rows)}**\n")
        f.write(f"- Distinct basins out (go to VASP loose): **{len(reps)}**\n")
        f.write(f"- Duplicates collapsed: **{collapsed}** ({pct:.0f}% of top-N)\n")
        if skipped:
            f.write(f"- Unbuildable/skipped: **{len(skipped)}** "
                    f"({', '.join(skipped)})\n")
        f.write("\nMatcher: `StructureMatcher(ltol=0.2, stol=0.3, angle_tol=5, "
                "primitive_cell=True)` (Test-12 validated). Greedy, best-energy-first: "
                "the lowest-energy member of each basin is its representative.\n\n")
        f.write("| # | basin representative (gid) | e/atom (eV) | basin size | "
                "duplicates absorbed |\n")
        f.write("|---:|---|---:|---:|---|\n")
        for i, rp in enumerate(reps, 1):
            dups = [m for m in rp["members"] if m != rp["row"]["gid"]]
            f.write(f"| {i} | {rp['row']['gid']} | {float(rp['row']['e_at']):.4f} | "
                    f"{rp['basin']} | {', '.join(dups) if dups else '—'} |\n")
        f.write(f"\n**Next:** the {len(reps)} distinct basins above are DFT-relaxed "
                "(VASP loose). See `distinct.csv`.\n")
    print(f"  wrote {report}")


if __name__ == "__main__":
    main()
