#!/usr/bin/env python3
"""
tidy.py <outdir>

Arrange a finished run into its final shape and drop everything that is not
needed to read, trust or reproduce the result.

Runs only after the verification passes. A failed run is left exactly as it is,
because every intermediate is evidence at that point.

Kept
    REPORT.md PLAN.txt STATE STATE.detail plan.json prep.json
    final.lmp     the force field, on its own
    ligpargen/    whole route only: LigParGen's own output for the molecule, in
                  all ten formats it writes (GROMACS, CHARMM, OpenMM, Tinker, Q,
                  Desmond, XPLOR, PQR, LAMMPS, BOSS). Not kept on the fragmented
                  route, where those files describe fragments rather than the
                  molecule and cannot be simulated.
    details/      final.mol2, final.FF.txt, the input, every log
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
    # The force field sits at the top. Everything else -- the mol2 and FF.txt it
    # came with, the input it was made from, every log -- goes into one folder
    # beside it, so the directory is the answer plus one place to look.
    work, logs, jobd = out / "work", out / "details" / "logs", out / ".job"
    ff, inp = out, out / "details" / "input"
    plan_path = out / ".job" / "plan.json"

    if not work.is_dir():
        print("nothing to tidy: no work/ directory")
        return 0
    missing = [d for d in DELIVERABLES if not (work / d).is_file()]
    if missing:
        print(f"refusing to tidy: {', '.join(missing)} not in work/", file=sys.stderr)
        return 3

    plan = json.loads(plan_path.read_text()) if plan_path.is_file() else {}
    ff.mkdir(exist_ok=True)
    inp.mkdir(parents=True, exist_ok=True)
    logs.mkdir(parents=True, exist_ok=True)

    # final.lmp is what was asked for; it sits at the top on its own. final.mol2
    # and final.FF.txt are how it was made, and go with the rest.
    shutil.move(str(work / "final.lmp"), str(ff / "final.lmp"))
    for d in DELIVERABLES:
        if d != "final.lmp" and (work / d).is_file():
            shutil.move(str(work / d), str(inp.parent / d))

    # On the whole route LigParGen ran on the molecule itself, so its output is a
    # ready-made export of it in nine other formats. On the fragmented route the
    # same files describe fragments, which is why they are only kept here.
    kept_lpg = 0
    if plan.get("route") == "whole":
        src = work / ".ligpargen_work" / "whole"
        if src.is_dir():
            lpg = inp.parent / "ligpargen"
            lpg.mkdir(exist_ok=True)
            stem = plan.get("molname") or "molecule"
            for f in sorted(src.iterdir()):
                if not f.is_file():
                    continue
                # "whole" is LigParGen's internal name for the single-molecule
                # run. Nothing inside the files refers to it, so renaming to the
                # molecule's name is safe and makes the directory self-explanatory.
                shutil.move(str(f), str(lpg / f.name.replace("whole", stem, 1)))
                kept_lpg += 1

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

    # every log in one place. The run writes into <outdir>/logs while it is going;
    # those move here too, or the directory it wrote into stays behind holding
    # them.
    run_logs = out / "logs"
    if run_logs.is_dir() and run_logs.resolve() != logs.resolve():
        for src in sorted(run_logs.iterdir()):
            if src.is_file():
                dest = logs / src.name
                if dest.exists():
                    dest = logs / f"run_{src.name}"
                shutil.move(str(src), str(dest))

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
    for leftover in (out / "logs", out / "work", out / "forcefield", out / "input"):
        try:
            leftover.rmdir()
        except OSError:
            pass
    print("  final.lmp")
    print(f"  details/     {'  '.join(d for d in DELIVERABLES if d != 'final.lmp')}  input  logs")
    print(f"  input/       {'  '.join(p.name for p in kept_inputs) or '(none)'}")
    if kept_lpg:
        print(f"  ligpargen/   {kept_lpg} files — the molecule in every format LigParGen writes")
    print(f"  logs/        {sum(1 for _ in logs.iterdir())} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
