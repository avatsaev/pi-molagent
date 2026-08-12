#!/usr/bin/env python3
"""
carve.py <design.json> <workdir>

Carve every fragment named in design.json. Writes <workdir>/carved.json and
prints one line per fragment.

Single implementation, used by plan.py at plan time and by job_body.sh in the
whole -> fragment fallback, so the two can never drift.

It iterates the design explicitly. The validated driver instead globbed
$WORKDIR/*.mol2 and subtracted a list of known stems, which submits whatever
else is sitting in the directory -- that is how a re-run resubmits fragments
from a previous route.
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from plan import parse_mol2_atoms  # noqa: E402


def carve(design_path, workdir):
    opls = Path(__file__).resolve().parent.parent.parent / "opls-pipeline" / "scripts"
    design = json.loads(Path(design_path).read_text())
    work = Path(workdir)
    src = design["input_mol2"]
    out = []

    for f in design["fragments"]:
        name, cuts = f["name"], f["cuts"]
        mol2 = work / f"{name}.mol2"
        if not cuts:
            shutil.copy(src, mol2)
            note = "whole molecule (copied)"
        else:
            cmd = ["python3", str(opls / "03_fragment_v2.py"), src, str(work),
                   "--name", name]
            for c in cuts:
                cmd += ["--cut", str(c["a"]), str(c["b"]), "--keep-side", c["keep"]]
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0 or not mol2.exists():
                print(f"CARVE FAIL {name}\n{r.stdout}\n{r.stderr}", file=sys.stderr)
                return None
            note = f"carved, {len(cuts)} cut(s)"
        n = len(parse_mol2_atoms(mol2))
        out.append({"name": name, "mol2": str(mol2), "atoms": n, "n_cuts": len(cuts)})
        print(f"  {name}: {note}, {n} atoms")

    (work / "carved.json").write_text(json.dumps(out, indent=2) + "\n")
    return out


def main():
    if len(sys.argv) != 3:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    return 0 if carve(sys.argv[1], sys.argv[2]) is not None else 3


if __name__ == "__main__":
    sys.exit(main())
