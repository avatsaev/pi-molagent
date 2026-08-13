#!/usr/bin/env python3
"""
tidy.py <outdir>

Arrange a finished run into its final shape and drop everything that is not
needed to read, trust or reproduce the result.

Runs only after the verification passes. A failed run is left exactly as it is,
because every intermediate is evidence at that point.

Kept
    REPORT.md PLAN.txt STATE STATE.detail plan.json prep.json
    forcefield/   final.lmp final.mol2 final.FF.txt
    input/        the mol2 that was actually parameterized
    logs/         every log, in one place
    .job/         the scheduler script, ids and job output

Dropped
    work/                LigParGen scratch, per-fragment mol2/lmp/z, the
                         compressor and re-compressor directories, the VMD
                         skeleton, design.json and carved.json. The cut list
                         survives in logs/design.log; the fragment sizes and the
                         bridge-radius window survive in plan.json.
    final.data           the topology skeleton, byte-identical to skeleton.data
                         and carrying no coefficients
    parameterized.log    appended unconditionally, so it says "ok" even when the
                         container never ran
    .job/config.local.json   the derived local-mode config, regenerated per run
    stale prep_*/job_* output from earlier attempts in this directory

plan.json paths are rewritten to the new locations so nothing in it dangles.
"""

import json
import shutil
import sys
from pathlib import Path

DELIVERABLES = ["final.lmp", "final.mol2", "final.FF.txt"]


def main():
    if len(sys.argv) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    out = Path(sys.argv[1]).resolve()
    work, logs, jobd = out / "work", out / "logs", out / ".job"
    ff, inp = out / "forcefield", out / "input"
    plan_path = out / "plan.json"

    if not work.is_dir():
        print("nothing to tidy: no work/ directory")
        return 0
    missing = [d for d in DELIVERABLES if not (work / d).is_file()]
    if missing:
        print(f"refusing to tidy: {', '.join(missing)} not in work/", file=sys.stderr)
        return 3

    plan = json.loads(plan_path.read_text()) if plan_path.is_file() else {}
    ff.mkdir(exist_ok=True)
    inp.mkdir(exist_ok=True)
    logs.mkdir(exist_ok=True)

    for d in DELIVERABLES:
        shutil.move(str(work / d), str(ff / d))

    # the structure that was actually parameterized, plus prep's converted file
    #
    # plan.json stores an ABSOLUTE path, which is only inside this directory if
    # the plan was made here. A plan copied from elsewhere points at the original
    # run, and moving that file would reach outside the directory being tidied
    # and damage another run. Nothing outside `out` is ever touched.
    kept_inputs = []
    struct = plan.get("structure", {}).get("path")
    if struct:
        sp = Path(struct)
        inside = out in sp.parents
        if sp.is_file() and inside:
            dest = inp / sp.name
            shutil.move(str(sp), str(dest))
            kept_inputs.append(dest)
            plan.setdefault("structure", {})["path"] = str(dest)
        elif sp.is_file():
            print(f"  not touching {sp}: outside {out}", file=sys.stderr)
    prep_mol2 = (plan.get("provenance") or {}).get("prep")
    prepared = out / "prepared"
    if prepared.is_dir():
        for f in prepared.iterdir():
            if f.is_file() and not (inp / f.name).exists():
                shutil.move(str(f), str(inp / f.name))
                kept_inputs.append(inp / f.name)
        shutil.rmtree(prepared, ignore_errors=True)

    # every log in one place
    # "*.log" already matches "*.vmd.log"; globbing both listed those twice and
    # the second move failed on a file that had already been moved.
    for src in sorted(set(work.glob("*.log"))):
        if src.name == "parameterized.log":
            continue
        dest = logs / src.name
        if dest.exists():
            dest = logs / f"work_{src.name}"
        shutil.move(str(src), str(dest))
    slurm = work / ".slurm"
    if slurm.is_dir():
        for src in slurm.glob("*.log"):
            shutil.move(str(src), str(logs / f"ligpargen_job_{src.name}"))

    shutil.rmtree(work, ignore_errors=True)

    # scheduler plumbing: keep this run's, drop earlier attempts
    if jobd.is_dir():
        (jobd / "config.local.json").unlink(missing_ok=True)
        for kind, idfile in (("job", "jobid"), ("prep", "prep_jobid")):
            cur = (jobd / idfile).read_text().strip() if (jobd / idfile).is_file() else None
            for f in jobd.glob(f"{kind}_*"):
                stem = f.name[len(kind) + 1:].split(".")[0]
                if stem.isdigit() and stem != cur:
                    f.unlink()

    # nothing in plan.json may point at something that was removed
    if plan:
        plan.pop("workdir", None)
        plan.pop("design_json", None)
        for f in plan.get("fragments", []):
            f.pop("mol2", None)
        plan["forcefield_dir"] = str(ff)
        plan["tidied"] = True
        plan_path.write_text(json.dumps(plan, indent=2) + "\n")

    n = sum(1 for _ in out.rglob("*") if _.is_file())
    print(f"tidied: {n} files remain")
    print(f"  forcefield/  {'  '.join(DELIVERABLES)}")
    print(f"  input/       {'  '.join(p.name for p in kept_inputs) or '(none)'}")
    print(f"  logs/        {sum(1 for _ in logs.iterdir())} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
